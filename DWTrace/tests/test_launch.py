from launch import reserve_socket


def test_random_port_reservation_does_not_reuse_existing_listener():
    sockets = []
    try:
        sockets = [reserve_socket() for _ in range(3)]
        ports = [s.getsockname()[1] for s in sockets]
        assert all(p > 0 for p in ports)
        assert len(set(ports)) == 3
        assert all(s.getsockname()[0] == '127.0.0.1' for s in sockets)
    finally:
        for sock in sockets:
            sock.close()
