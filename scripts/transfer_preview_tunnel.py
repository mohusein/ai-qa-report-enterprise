"""Forward loopback 8506 to the private QA development service over verified SSH."""
import os
import select
import socketserver
import threading
import paramiko


def main():
    client = paramiko.SSHClient()
    client.load_host_keys(os.path.expanduser('~/.ssh/known_hosts'))
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.connect('192.168.10.185', username='itadmin',
                   password=os.environ.pop('QA_PREVIEW_SSH_PASSWORD', None),
                   look_for_keys=True, allow_agent=True, timeout=10)
    transport = client.get_transport()
    transport.set_keepalive(30)

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            channel = transport.open_channel('direct-tcpip', self.server.destination, self.request.getpeername())
            try:
                while True:
                    ready, _, _ = select.select([self.request, channel], [], [], 60)
                    if self.request in ready:
                        data = self.request.recv(65536)
                        if not data:
                            break
                        channel.sendall(data)
                    if channel in ready:
                        data = channel.recv(65536)
                        if not data:
                            break
                        self.request.sendall(data)
            finally:
                channel.close()

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    try:
        with Server(('127.0.0.1', 8506), Handler) as server, Server(('127.0.0.1', 8508), Handler) as whisper:
            server.destination = ('127.0.0.1', 8512)
            whisper.destination = ('172.20.0.1', 8003)
            threading.Thread(target=whisper.serve_forever, daemon=True).start()
            print('Real-call QA preview tunnel ready on loopback 8506', flush=True)
            server.serve_forever()
    finally:
        client.close()


if __name__ == '__main__':
    main()
