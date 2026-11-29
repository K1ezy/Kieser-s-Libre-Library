"""Probe five independent page clients and WebSockets against a running server.

Run: python -m tools.check_lan_capacity --url http://127.0.0.1:8080
This does not measure AI generation latency or the reliability of a remote Wi-Fi link.
"""

import argparse
import asyncio
import re
import statistics
import time

import httpx
import socketio


async def probe(url: str, clients: int, rounds: int, hold_seconds: float) -> None:
    timings = []
    errors = []
    connected = 0
    all_connected = asyncio.Event()

    async def visitor(number: int) -> None:
        nonlocal connected
        async with httpx.AsyncClient(timeout=10.0) as client:
            socket = socketio.AsyncClient(reconnection=False)
            try:
                start = time.perf_counter()
                response = await client.get(f"{url.rstrip('/')}/login")
                response.raise_for_status()
                timings.append((time.perf_counter() - start) * 1000)
                match = re.search(r"'client_id': '([^']+)'", response.text)
                if not match:
                    raise ValueError("NiceGUI client ID missing from login page")
                cookie = "; ".join(f"{key}={value}" for key, value in client.cookies.items())
                await socket.connect(
                    f"{url.rstrip('/')}?client_id={match.group(1)}&next_message_id=0",
                    socketio_path="_nicegui_ws/socket.io",
                    transports=["websocket"],
                    headers={"Cookie": cookie, "Origin": url.rstrip('/')},
                    wait_timeout=10,
                )
                connected += 1
                if connected == clients:
                    all_connected.set()
                await asyncio.wait_for(all_connected.wait(), timeout=15)
                for _ in range(rounds - 1):
                    start = time.perf_counter()
                    response = await client.get(f"{url.rstrip('/')}/login")
                    response.raise_for_status()
                    timings.append((time.perf_counter() - start) * 1000)
                await asyncio.sleep(hold_seconds)
                if not socket.connected:
                    raise RuntimeError("WebSocket disconnected during hold period")
            except (httpx.HTTPError, socketio.exceptions.ConnectionError, ValueError,
                    RuntimeError, asyncio.TimeoutError) as exc:
                errors.append(f"client {number}: {exc}")
            finally:
                await socket.disconnect()

    await asyncio.gather(*(visitor(number + 1) for number in range(clients)))
    if timings:
        ordered = sorted(timings)
        p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
        print(
            f"{clients} clients, {rounds} requests each, WebSockets held {hold_seconds:g}s: "
            f"{len(timings)} succeeded, {len(errors)} failed; "
            f"median {statistics.median(timings):.0f} ms, p95 {p95:.0f} ms"
        )
    else:
        print(f"0 succeeded, {len(errors)} failed")
    for error in errors[:5]:
        print(error)
    if errors:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--clients", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--hold-seconds", type=float, default=30)
    args = parser.parse_args()
    if args.clients < 1 or args.rounds < 1 or args.hold_seconds < 0:
        parser.error("clients and rounds must be positive; hold-seconds cannot be negative")
    asyncio.run(probe(args.url, args.clients, args.rounds, args.hold_seconds))


if __name__ == "__main__":
    main()
