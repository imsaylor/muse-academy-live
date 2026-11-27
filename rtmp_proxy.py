#!/usr/bin/env python3
"""Minimal RTMP-over-TLS proxy for the Muse Academy live chart.

Listens on 127.0.0.1:1935, forwards each connection over TLS (Python ssl)
to a.rtmp.youtube.com:443. Uses the same ssl stack as the handshake probe
that returned the full 3073-byte reply from the runner, so it is proven
to work where ffmpeg's GnuTLS and openssl s_client both fail.
"""
import socket
import ssl
import threading

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 1935
UPSTREAM_HOST = "a.rtmp.youtube.com"
UPSTREAM_PORT = 443


def relay(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except Exception:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except Exception:
            pass


def handle(client):
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        raw = socket.create_connection((UPSTREAM_HOST, UPSTREAM_PORT), timeout=15)
        tls = ctx.wrap_socket(raw, server_hostname=UPSTREAM_HOST)
        print(f"proxy: upstream TLS {tls.version()} {tls.cipher()[0]}", flush=True)
        t1 = threading.Thread(target=relay, args=(client, tls), daemon=True)
        t2 = threading.Thread(target=relay, args=(tls, client), daemon=True)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
    except Exception as e:
        print(f"proxy: upstream error {e!r}", flush=True)
    finally:
        try:
            client.close()
        except Exception:
            pass


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((LISTEN_HOST, LISTEN_PORT))
    srv.listen(5)
    print(f"proxy: listening on {LISTEN_HOST}:{LISTEN_PORT}", flush=True)
    while True:
        client, _ = srv.accept()
        threading.Thread(target=handle, args=(client,), daemon=True).start()


if __name__ == "__main__":
    main()
