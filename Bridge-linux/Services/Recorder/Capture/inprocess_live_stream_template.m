/*
 * ATV3 foreground UIKit -> Mac streaming capture (experimental).
 * Runs in the AppleTV GUI process, not in ScreenRecorder's controller and
 * never hooks or patches backboardd. All network I/O uses a worker thread.
 * Captures 320x180 BGRA once per second. Queue depth = one frame.
 *
 * Session config is staged separately on-device, 0600 owned by mobile:
 * /var/mobile/Library/Preferences/org.atv3.scrlive.SESSION.plist
 * Keys: host (BRIDGE_IP), port (8910), bearer_token, session
 * Stop file: /var/tmp/scrlive_SESSION.stop
 *
 * User must return to ordinary UI after pressing Start. Video overlays and
 * protected content are NOT captured; prolonged black/unsafe frames fail.
 */
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <dlfcn.h>
#import <mach/mach.h>
#import <stdint.h>
#import <unistd.h>
#import <string.h>

#define SC_W 320
#define SC_H 180
#define SC_PIX (SC_W*SC_H)
#define SC_BYTES (SC_PIX*4)
#define SC_SESSION "SESSION_REPLACE"
#define SC_CLASS SCRLiveCapture_SESSION_REPLACE
#define SC_CONFIG "/var/mobile/Library/Preferences/org.atv3.scrlive.SESSION_REPLACE.plist"
#define SC_STOP "/var/tmp/scrlive_SESSION_REPLACE.stop"
#define SC_REPORT "/var/tmp/scrlive_SESSION_REPLACE.report"
#define SC_ABSOLUTE_RSS_LIMIT (128ULL*1024*1024)
#define SC_MAX_RSS_INCREASE (48ULL*1024*1024)

static uint64_t SCResidentBytes(void) {
    mach_task_basic_info_data_t info;
    mach_msg_type_number_t count=MACH_TASK_BASIC_INFO_COUNT;
    kern_return_t result=task_info(mach_task_self(),MACH_TASK_BASIC_INFO,
                                   (task_info_t)&info,&count);
    return result==KERN_SUCCESS?(uint64_t)info.resident_size:0;
}

@interface SC_CLASS : NSObject {
    NSTimer *_timer;
    NSCondition *_guard;
    NSData *_pending;
    BOOL _pendingRepeat;
    NSInteger _pendingPts;
    BOOL _stop;
    BOOL _failed;
    NSString *_endReason;
    BOOL _hasCaptured;
    NSUInteger _frameCount;
    NSUInteger _blankCount;
    NSUInteger _queueDrops;
    uint64_t _lastHash;
    uint8_t *_pixels;
    CFAbsoluteTime _firstTick;
    uint64_t _initialRSS;
    UIImage*(*_snapshot)(void);
    NSString *_server;
    NSString *_token;
    NSString *_session;
}
- (void)startOnMain:(id)unused;
- (void)captureTick:(id)timer;
- (void)uploader:(id)unused;
- (void)requestStop;
- (void)requestStopWithReason:(NSString *)reason;
- (void)holdLastFrameAt:(NSInteger)pts;
- (void)requestStopFromUploader:(id)unused;
- (void)requestStopFromMacResponse:(id)unused;
- (void)writeReport:(NSString*)line;
@end

@implementation SC_CLASS

- (void)writeReport:(NSString*)line {
    NSString *entry=[NSString stringWithFormat:@"%.0f %@\n",
        [NSDate date].timeIntervalSince1970*1000.0,line?:@""];
    @synchronized(self) {
        NSFileHandle *f=[NSFileHandle fileHandleForWritingAtPath:@SC_REPORT];
        if(!f) {
            [[NSData data] writeToFile:@SC_REPORT atomically:YES];
            f=[NSFileHandle fileHandleForWritingAtPath:@SC_REPORT];
        }
        if(f) {
            [f seekToEndOfFile];
            [f writeData:[entry dataUsingEncoding:NSUTF8StringEncoding]];
            [f closeFile];
        }
    }
}

- (void)startOnMain:(id)unused {
    (void)unused;
    @autoreleasepool {
        if(![NSThread isMainThread])return;
        NSDictionary*cfg=[NSDictionary dictionaryWithContentsOfFile:@SC_CONFIG];
        NSString*host=[cfg objectForKey:@"host"];
        NSString*token=[cfg objectForKey:@"bearer_token"];
        NSString*job=[cfg objectForKey:@"session"];
        if(![host isKindOfClass:[NSString class]] ||
           ![host isEqualToString:@"BRIDGE_IP"] ||
           ![token isKindOfClass:[NSString class]] ||
           [token length]<24 || ![job isEqualToString:@SC_SESSION]) {
            [self writeReport:@"CONFIG_INVALID"];
            [self release];return;
        }
        _server=[[NSString alloc]initWithFormat:@"http://%@:8910",host];
        _token=[token copy];
        _session=[job copy];
        _guard=[[NSCondition alloc]init];
        _pixels=(uint8_t*)malloc(SC_BYTES);
        void*ui=dlopen("/System/Library/Frameworks/UIKit.framework/UIKit",
                       RTLD_LAZY|RTLD_LOCAL);
        _snapshot=ui?(UIImage*(*)(void))dlsym(ui,"_UICreateScreenUIImage"):NULL;
        if(!_guard || !_pixels || !_snapshot) {
            [self writeReport:@"NATIVE_CAPTURE_SETUP_FAILED"];
            if(_pixels)free(_pixels);
            [_guard release];[_token release];[_server release];[_session release];
            [self release];return;
        }
        _firstTick=CFAbsoluteTimeGetCurrent();
        _initialRSS=SCResidentBytes();
        [self writeReport:[NSString stringWithFormat:
            @"START_RSS_BYTES_%llu",(unsigned long long)_initialRSS]];
        [NSThread detachNewThreadSelector:@selector(uploader:)
                toTarget:self withObject:nil];
        _timer=[[NSTimer scheduledTimerWithTimeInterval:1.0 target:self
                selector:@selector(captureTick:) userInfo:nil repeats:YES] retain];
        [self writeReport:@"STARTED_1FPS_BACKGROUND_UPLOAD"];
        // The independent timer and detached worker retain this instance;
        // ScreenRecorder appliance controller does not own the session.
        [self release];
    }
}

- (void)requestStopWithReason:(NSString *)reason {
    [_guard lock];
    if(!_endReason) _endReason=[reason copy];
    _stop=YES;
    [_guard signal];
    [_guard unlock];
    if(_timer) {
        [_timer invalidate];
        [_timer release];
        _timer=nil;
    }
}

- (void)requestStop {
    [self requestStopWithReason:@"capture-failure"];
}

- (void)requestStopFromUploader:(id)unused {
    (void)unused;
    [self requestStopWithReason:@"upload-failure"];
}

- (void)requestStopFromMacResponse:(id)unused {
    (void)unused;
    [self requestStopWithReason:@"user-stop"];
}

- (void)holdLastFrameAt:(NSInteger)pts {
    if(!_hasCaptured)return;
    [_guard lock];
    if(_pending) {
        _queueDrops++;
        [_pending release];
    }
    _pending=[[NSData data] copy];
    _pendingRepeat=YES;
    _pendingPts=pts;
    _frameCount++;
    [_guard signal];
    [_guard unlock];
}

- (void)captureTick:(id)timer {
    (void)timer;
    @autoreleasepool {
        if(access(SC_STOP,F_OK)==0) {
            [self writeReport:@"STOP_MARKER_DETECTED"];
            [self requestStopWithReason:@"user-stop"];return;
        }
        [_guard lock];
        BOOL failed=_failed;
        [_guard unlock];
        if(failed) {
            [self writeReport:@"UPLOADER_FAILURE_STOP"];
            [self requestStop];return;
        }
        uint64_t currentRSS=SCResidentBytes();
        if(currentRSS && (currentRSS>SC_ABSOLUTE_RSS_LIMIT ||
            (_initialRSS && currentRSS>_initialRSS+SC_MAX_RSS_INCREASE))) {
            [self writeReport:[NSString stringWithFormat:
                 @"FAIL_RSS_PRESSURE_BYTES_%llu_BASE_%llu",
                 (unsigned long long)currentRSS,
                 (unsigned long long)_initialRSS]];
            [self requestStopWithReason:@"capture-failure"];
            return;
        }
        CFAbsoluteTime t0=CFAbsoluteTimeGetCurrent();
        UIImage*pic=_snapshot();
        if(!pic || ![pic isKindOfClass:[UIImage class]] || !pic.CGImage) {
            // The private UIKit Create API transfers ownership even when
            // the returned object is not drawable.
            if(pic) [pic release];
            _blankCount++;
            [self holdLastFrameAt:(NSInteger)((CFAbsoluteTimeGetCurrent()-_firstTick)*1000)];
            if(!_hasCaptured && _blankCount>=60) {
                [self writeReport:@"FAIL_NO_INITIAL_CAPTURE_AFTER_60_SECONDS"];
                [self requestStop];
            }
            return;
        }
        CGImageRef cg=pic.CGImage;
        size_t iw=CGImageGetWidth(cg),ih=CGImageGetHeight(cg);
        if(iw<320||ih<180||iw>4096||ih>2160) {
            [pic release];
            [self writeReport:@"FAIL_INVALID_IMAGE_SIZE"];
            [self requestStop];return;
        }
        memset(_pixels,0,SC_BYTES);
        CGColorSpaceRef cs=CGColorSpaceCreateDeviceRGB();
        CGContextRef ctx=CGBitmapContextCreate(_pixels,SC_W,SC_H,8,
           SC_W*4,cs,kCGImageAlphaPremultipliedFirst|kCGBitmapByteOrder32Little);
        CGColorSpaceRelease(cs);
        if(!ctx) {
            [pic release];
            [self writeReport:@"FAIL_NO_BITMAP_CONTEXT"];
            [self requestStop];return;
        }
        CGContextSetInterpolationQuality(ctx,kCGInterpolationLow);
        CGContextDrawImage(ctx,CGRectMake(0,0,SC_W,SC_H),cg);
        CGContextRelease(ctx);
        // _UICreateScreenUIImage is Create-rule (+1), not autoreleased:
        // a one-shot on-device retainCount probe confirmed nested
        // autorelease-pool drain does NOT release its returned UIImage.
        // Retaining each native 1080p source leaks ~8MB per capture.
        [pic release];
        pic=nil;
        unsigned nonzero=0;
        uint64_t digest=1469598103934665603ULL;
        for(unsigned i=0;i<SC_BYTES;i+=4) {
            nonzero+=(_pixels[i]||_pixels[i+1]||_pixels[i+2]);
            digest=(digest^_pixels[i])*1099511628211ULL;
            digest=(digest^_pixels[i+1])*1099511628211ULL;
            digest=(digest^_pixels[i+2])*1099511628211ULL;
        }
        if(nonzero<100) {
            _blankCount++;
            if(_blankCount==1 || _blankCount%20==0) {
                [self writeReport:@"BLACK_LAYER_HOLDING_PREVIOUS_FRAME"];
            }
            [self holdLastFrameAt:(NSInteger)((CFAbsoluteTimeGetCurrent()-_firstTick)*1000)];
            if(!_hasCaptured && _blankCount>=60) {
                [self writeReport:@"FAIL_NO_INITIAL_CAPTURE_AFTER_60_SECONDS"];
                [self requestStop];
            }
            return;
        }
        _blankCount=0;
        // Never send a frame with a zero timestamp; the first valid frame
        // starts the Mac recording clock at t=0.
        NSInteger pts=(NSInteger)((CFAbsoluteTimeGetCurrent()-_firstTick)*1000.0);
        BOOL same=_hasCaptured && digest==_lastHash;
        _hasCaptured=YES;
        _lastHash=digest;
        NSData*frame=same?[NSData data]:[NSData dataWithBytes:_pixels length:SC_BYTES];
        [_guard lock];
        if(_pending) {
            _queueDrops++;
            [_pending release];
        }
        _pending=[frame copy];
        _pendingRepeat=same;
        _pendingPts=pts;
        _frameCount++;
        [_guard signal];
        [_guard unlock];
        if(_frameCount%5==0)
            [self writeReport:[NSString stringWithFormat:
               @"HEARTBEAT_FRAMES_%lu_PTS_%ld_DROPS_%lu_RSS_%llu",
               (unsigned long)_frameCount,(long)pts,
               (unsigned long)_queueDrops,
               (unsigned long long)SCResidentBytes()]];
        if(CFAbsoluteTimeGetCurrent()-t0>0.5) {
            [self writeReport:@"WARNING_SLOW_SCREENSHOT"];
        }
    }
}

- (BOOL)upload:(NSString*)suffix data:(NSData*)payload pts:(NSInteger)pts {
    @autoreleasepool {
        NSURL*url=[NSURL URLWithString:
            [_server stringByAppendingFormat:@"/v1/live/%@",suffix]];
        NSMutableURLRequest*req=[NSMutableURLRequest requestWithURL:url
               cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
               timeoutInterval:8.0];
        [req setHTTPMethod:@"POST"];
        [req setValue:[@"Bearer " stringByAppendingString:_token]
           forHTTPHeaderField:@"Authorization"];
        [req setValue:_session forHTTPHeaderField:@"X-ATV3-Session"];
        [req setValue:[NSString stringWithFormat:@"%ld",(long)pts]
           forHTTPHeaderField:@"X-ATV3-PTS-Ms"];
        [req setHTTPBody:payload?:[NSData data]];
        if([suffix isEqualToString:@"end"]) {
            [_guard lock];
            NSString *end=[_endReason copy];
            [_guard unlock];
            [req setValue:end ?: @"unknown"
                forHTTPHeaderField:@"X-ATV3-End-Reason"];
            [end release];
        }
        NSHTTPURLResponse *response=nil;
        NSError*error=nil;
        NSData*result=[NSURLConnection sendSynchronousRequest:req
                    returningResponse:(NSURLResponse**)&response error:&error];
        (void)result;
        if(error || !response || [response statusCode]!=200) {
            [self writeReport:[NSString stringWithFormat:
                @"UPLOAD_%@_FAIL_HTTP_%ld_ERROR_%ld",suffix,
                (long)[response statusCode],(long)[error code]]];
            return NO;
        }
        if(![suffix isEqualToString:@"end"] && [result length]) {
            id obj=[NSJSONSerialization JSONObjectWithData:result
                                          options:0 error:NULL];
            if([obj isKindOfClass:[NSDictionary class]] &&
                [[obj objectForKey:@"stop_requested"] boolValue]) {
                [self writeReport:@"MAC_FRAME_RESPONSE_REQUESTED_STOP"];
                // Schedule on the GUI thread, but NEVER wait for that thread.
                // In particular, it may be blocked when a video layer changes.
                [self performSelectorOnMainThread:@selector(requestStopFromMacResponse:)
                                   withObject:nil waitUntilDone:NO];
            }
        }
        return YES;
    }
}

- (void)uploader:(id)unused {
    (void)unused;
    @autoreleasepool {
        NSUInteger sent=0;
        BOOL uploadOK=YES;
        while(YES) {
            [_guard lock];
            while(!_pending && !_stop) [_guard wait];
            BOOL stopped=_stop;
            NSData*payload=[_pending retain];
            BOOL repeat=_pendingRepeat;
            NSInteger pts=_pendingPts;
            [_pending release];
            _pending=nil;
            [_guard unlock];
            if(payload) {
                BOOL ok=[self upload:(repeat?@"repeat":@"frame")
                                 data:payload pts:pts];
                [payload release];
                if(!ok) {
                    uploadOK=NO;
                    [_guard lock];
                    _failed=YES;
                    if(_endReason) [_endReason release];
                    _endReason=[@"upload-failure" copy];
                    _stop=YES;
                    [_guard signal];
                    [_guard unlock];
                    // Do not wait synchronously for the GUI main run loop:
                    // it can be blocked or restarting during upload failure.
                    [self performSelectorOnMainThread:@selector(requestStopFromUploader:)
                                      withObject:nil waitUntilDone:NO];
                    break;
                }
                sent++;
            }
            if(stopped)break;
        }
        // Always notify Mac to finalize: it can then mark success only if
        // actual accepted frame bytes have produced a verified H.264 MP4.
        BOOL ended=[self upload:@"end" data:[NSData data] pts:0];
        [self writeReport:[NSString stringWithFormat:
            @"UPLOADER_DONE_SENT_%lu_CAPTURED_%lu_DROP_%lu_OK_%d_END_ACK_%d",
            (unsigned long)sent,(unsigned long)_frameCount,
            (unsigned long)_queueDrops,uploadOK,ended]];
        [_guard lock];[_pending release];_pending=nil;
        [_endReason release];_endReason=nil;
        [_guard unlock];
        free(_pixels);_pixels=NULL;
        [_guard release];_guard=nil;
        [_server release];[_token release];[_session release];
    }
}
@end

__attribute__((constructor))static void SCEntry_SESSION_REPLACE(void) {
    @autoreleasepool {
        SC_CLASS*rec=[[SC_CLASS alloc]init];
        [rec performSelectorOnMainThread:@selector(startOnMain:)
              withObject:nil waitUntilDone:NO];
    }
}
