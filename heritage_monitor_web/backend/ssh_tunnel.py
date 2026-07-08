import socket
import threading
import paramiko


class SSHTunnel:
    def __init__(self, ssh_host, ssh_port, ssh_user, ssh_password=None, ssh_pkey=None):
        self.ssh_host = ssh_host
        self.ssh_port = ssh_port
        self.ssh_user = ssh_user
        self.ssh_password = ssh_password
        self.ssh_pkey = ssh_pkey
        self._transport = None
        self._forwards = []

    def start(self):
        sock = socket.create_connection((self.ssh_host, self.ssh_port), timeout=10)
        self._transport = paramiko.Transport(sock)
        self._transport.start_client()
        if self.ssh_pkey:
            self._transport.auth_publickey(self.ssh_user, self.ssh_pkey)
        else:
            self._transport.auth_password(self.ssh_user, self.ssh_password)
        return self

    def forward(self, local_port, remote_host, remote_port):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", local_port))
        listener.listen(5)
        listener.settimeout(1)

        def _accept_loop():
            while True:
                try:
                    client, addr = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    channel = self._transport.open_channel(
                        "direct-tcpip", (remote_host, remote_port), addr
                    )
                except Exception:
                    try:
                        client.close()
                    except Exception:
                        pass
                    continue

                def _pipe(src, dst):
                    try:
                        while True:
                            data = src.recv(4096)
                            if not data:
                                break
                            dst.sendall(data)
                    except Exception:
                        pass
                    finally:
                        try:
                            src.close()
                        except Exception:
                            pass
                        try:
                            dst.close()
                        except Exception:
                            pass

                t1 = threading.Thread(target=_pipe, args=(client, channel), daemon=True)
                t2 = threading.Thread(target=_pipe, args=(channel, client), daemon=True)
                t1.start()
                t2.start()

        t = threading.Thread(target=_accept_loop, daemon=True)
        t.start()
        self._forwards.append((listener, t))
        return listener

    def stop(self):
        for listener, _ in self._forwards:
            try:
                listener.close()
            except Exception:
                pass
        self._forwards.clear()
        if self._transport:
            try:
                self._transport.close()
            except Exception:
                pass
