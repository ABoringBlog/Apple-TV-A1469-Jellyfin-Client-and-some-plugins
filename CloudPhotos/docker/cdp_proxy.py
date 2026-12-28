import socket,select,threading,re
def handle(c):
    try:
        u=socket.create_connection(('127.0.0.1',9222),timeout=4)
        first=True
        while True:
            r,_,_=select.select([c,u],[],[],30)
            if not r: break
            for src in r:
                data=src.recv(65536)
                if not data: raise EOFError
                if src is c and first:
                    first=False
                    # Chromium rejects DevTools websocket handshakes whose
                    # Host/Origin are not localhost; this proxy is loopback-only.
                    data=re.sub(rb'(?im)^Host:.*$',b'Host: 127.0.0.1:9222',data)
                    data=re.sub(rb'(?im)^Origin:.*$',b'Origin: http://127.0.0.1:9222',data)
                (u if src is c else c).sendall(data)
    except Exception:
        pass
    finally:
        try:c.close()
        except Exception:pass
srv=socket.socket(); srv.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); srv.bind(('0.0.0.0',9223)); srv.listen(16)
while True:
    c,_=srv.accept(); threading.Thread(target=handle,args=(c,),daemon=True).start()
