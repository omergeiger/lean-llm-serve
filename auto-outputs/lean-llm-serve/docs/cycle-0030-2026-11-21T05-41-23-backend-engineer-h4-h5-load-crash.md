# Backend-engineer - H4 load tests and H5 crash recovery (cycle 30)
- tests/load: priority load (20 seeded trials, ~1.5 s), sustained load (LLS_LOAD_SECONDS default 20; 1922 requests all 200; queued 105-110; memory flat). `slow` marker, default addopts skip it; run with -m load.
- tests/integration/test_crash_recovery.py: SIGKILL gives TransportError to all 5 clients; restart ok, open wake row closed as lost. SIGTERM: queued get 503 queue_wait_timeout retry-after 30, running finish.
- src: Scheduler.close(), uvicorn Server subclass in __main__.py.
- AD-61 test design, AD-62 reservations over-counted after SIGKILL (fail closed, accepted).
- Results: 512 passed 1 deselected; -m load 3 passed.
