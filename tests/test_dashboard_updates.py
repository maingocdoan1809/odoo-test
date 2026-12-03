from http.client import HTTPConnection
from threading import Thread

from oqa import store
from oqa.web import server


def test_sse_notifies_after_a_commit_on_another_connection(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path))
    sid = store.new_session("test", "workbook.xlsx")
    store.add_cases(sid, [{"id": "C1"}])
    dashboard, _ = server.serve(port=0, open_browser=False)
    worker = Thread(target=dashboard.serve_forever, daemon=True)
    worker.start()
    client = HTTPConnection("127.0.0.1", dashboard.server_port, timeout=4)
    try:
        client.request("GET", "/api/updates")
        response = client.getresponse()
        assert response.getheader("Content-Type") == "text/event-stream"

        def read_change():
            assert response.readline() == b"event: change\n"
            assert response.readline() == b"data: {}\n"
            assert response.readline() == b"\n"

        read_change()
        # Case updates can commit without creating a separate row in events.
        store.update_case(sid, "C1", status="RUNNING")
        read_change()
        assert server.state(sid)["cases"][0]["status"] == "RUNNING"
        response.close()
    finally:
        client.close()
        dashboard.shutdown()
        dashboard.server_close()
        worker.join(timeout=4)
