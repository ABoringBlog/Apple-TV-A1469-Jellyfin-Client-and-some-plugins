/* Finite foreground ATV3 main-thread screenshot research recorder.
 * 24 frames @ nominal 4 fps, 320x180 BGRA; guaranteed self-stop.
 * Uses UIKit screenshot API from foreground GUI main thread.
 * Does NOT intercept backboardd or patch any other app/system file.
 */
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <dlfcn.h>
#import <stdint.h>
#include <fcntl.h>
#include <unistd.h>
#define SCRW 320
#define SCRH 180
#define SCRMAX 24
@interface SCRFiniteLiveCaptureV1 : NSObject {
  NSTimer *_timer;
  NSMutableString *_report;
  UIImage*(*_capture)(void);
  uint8_t *_pixels;
  NSInteger _frameIndex;
  CFAbsoluteTime _begun;
}
- (void)begin:(id)unused;
- (void)tick:(NSTimer *)timer;
- (void)finish;
@end
@implementation SCRFiniteLiveCaptureV1
- (void)begin:(id)unused {
 (void)unused;
 if(![NSThread isMainThread])return;
 _report=[[NSMutableString alloc]initWithString:@"FINITE_UIKIT_CAPTURE_V1\n"];
 _frameIndex=0;
 _begun=CFAbsoluteTimeGetCurrent();
 _pixels=(uint8_t*)calloc(SCRW*SCRH*4,1);
 void*module=dlopen("/System/Library/Frameworks/UIKit.framework/UIKit",RTLD_LAZY|RTLD_LOCAL);
 _capture=module?(UIImage*(*)(void))dlsym(module,"_UICreateScreenUIImage"):NULL;
 if(!_capture || !_pixels){
   [_report appendString:@"INIT_FAILED\n"];
   [self finish];return;
 }
 _timer=[[NSTimer scheduledTimerWithTimeInterval:0.25 target:self
   selector:@selector(tick:) userInfo:nil repeats:YES] retain];
 [self tick:_timer];
}
- (void)tick:(NSTimer *)timer {
 (void)timer;
 if(_frameIndex>=SCRMAX || CFAbsoluteTimeGetCurrent()-_begun>10.0){
   [self finish];return;
 }
 CFAbsoluteTime started=CFAbsoluteTimeGetCurrent();
 UIImage*pic=_capture();
 if(!pic || ![pic isKindOfClass:[UIImage class]] || !pic.CGImage) {
   [_report appendFormat:@"CAPTURE_%ld_NO_IMAGE\n",(long)_frameIndex];
   [self finish];return;
 }
 CGImageRef image=pic.CGImage;
 size_t width=CGImageGetWidth(image),height=CGImageGetHeight(image);
 if(width<320 || height<180 || width>4096 || height>2160){
   [_report appendFormat:@"CAPTURE_%ld_BAD_SOURCE_%lux%lu\n",
     (long)_frameIndex,(unsigned long)width,(unsigned long)height];
   [self finish];return;
 }
 memset(_pixels,0,SCRW*SCRH*4);
 CGColorSpaceRef space=CGColorSpaceCreateDeviceRGB();
 CGContextRef ctx=CGBitmapContextCreate(_pixels,SCRW,SCRH,8,SCRW*4,
   space,kCGImageAlphaPremultipliedFirst|kCGBitmapByteOrder32Little);
 CGColorSpaceRelease(space);
 if(!ctx){[self finish];return;}
 CGContextSetInterpolationQuality(ctx,kCGInterpolationLow);
 CGContextDrawImage(ctx,CGRectMake(0,0,SCRW,SCRH),image);
 CGContextRelease(ctx);
 unsigned colored=0;
 uint64_t fingerprint=1469598103934665603ULL;
 for(size_t k=0;k<SCRW*SCRH*4;k+=32){
   colored+=(_pixels[k] || _pixels[k+1] || _pixels[k+2]);
   fingerprint=(fingerprint^_pixels[k])*1099511628211ULL;
 }
 if(colored<200){
   [_report appendFormat:@"CAPTURE_%ld_BLANK\n",(long)_frameIndex];
   [self finish];return;
 }
 char name[140];
 snprintf(name,sizeof(name),"/var/tmp/scr_finite_v1_%02ld.bgra",(long)_frameIndex);
 int fd=open(name,O_WRONLY|O_CREAT|O_EXCL,0600);
 if(fd<0){[_report appendFormat:@"WRITE_%ld_OPEN_FAILED\n",(long)_frameIndex];[self finish];return;}
 size_t n=SCRW*SCRH*4;const uint8_t*data=_pixels;
 BOOL success=YES;
 while(n){
   ssize_t written=write(fd,data,n);
   if(written<=0){success=NO;break;}
   n-=(size_t)written;data+=(size_t)written;
 }
 close(fd);
 if(!success){unlink(name);[self finish];return;}
 CFAbsoluteTime end=CFAbsoluteTimeGetCurrent();
 [_report appendFormat:@"FRAME=%ld PTS_MS=%.0f CAPTURE_MS=%.1f NONZERO_SAMPLES=%u HASH=%llu\n",
   (long)_frameIndex,(started-_begun)*1000.0,(end-started)*1000.0,
   colored,(unsigned long long)fingerprint];
 _frameIndex++;
 if(_frameIndex>=SCRMAX)[self finish];
}
- (void)finish {
 [_timer invalidate];[_timer release];_timer=nil;
 if(_report){
   [_report appendFormat:@"END FRAMES=%ld ELAPSED_MS=%.0f\n",(long)_frameIndex,
     (CFAbsoluteTimeGetCurrent()-_begun)*1000.0];
   [_report writeToFile:@"/var/tmp/scr_finite_v1_report.log" atomically:YES
     encoding:NSUTF8StringEncoding error:NULL];
 }
 if(_pixels)free(_pixels);
 [_report release];_report=nil;
 [self release];
}
@end
__attribute__((constructor))
static void SCRFiniteV1Entry(void){
 @autoreleasepool{
   SCRFiniteLiveCaptureV1*rec=[[SCRFiniteLiveCaptureV1 alloc]init];
   [rec performSelectorOnMainThread:@selector(begin:) withObject:nil waitUntilDone:NO];
 }
}
