"""Durability checks against a disposable, loopback-only broker."""

import asyncio
import re
import shutil
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import patch

import nats
import pytest
from nats.errors import TimeoutError as NatsTimeout
from nats.js.api import AckPolicy, ConsumerConfig
from nats.js.client import JetStreamContext

from kryten import KrytenClient, KrytenTimeoutError, KrytenValidationError, MockKrytenClient


def config(url: str) -> dict:
    return {
        "nats": {"servers": [url]},
        "channels": [{"domain": "example.test", "channel": "synthetic"}],
    }


@pytest.fixture
async def broker(tmp_path: Path) -> AsyncIterator[str]:
    server = shutil.which("nats-server")
    if not server:
        pytest.skip("nats-server is required for the isolated broker test")
    log = tmp_path / "broker.log"
    with log.open("wb") as output:
        process = subprocess.Popen(
            [server, "-js", "-a", "127.0.0.1", "-p", "-1", "-sd", str(tmp_path / "store")],
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    try:
        for _ in range(100):
            match = re.search(
                r"Listening for client connections on 127\.0\.0\.1:(\d+)", log.read_text()
            )
            if match:
                yield f"nats://127.0.0.1:{match[1]}"
                return
            if process.poll() is not None:
                break
            await asyncio.sleep(0.05)
        pytest.fail(f"Disposable broker failed to start: {log.read_text()}")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


@pytest.mark.asyncio
async def test_lost_receipt_and_unacked_delivery_survive_worker_restart(broker: str) -> None:
    admin = await nats.connect(broker)
    try:
        js = admin.jetstream()
        await js.add_stream(name="SYNTHETIC", subjects=["fixture.observation"])
        await js.add_consumer(
            "SYNTHETIC",
            ConsumerConfig(durable_name="worker", ack_wait=0.15, ack_policy=AckPolicy.EXPLICIT),
        )
        await js.add_consumer(
            "SYNTHETIC", ConsumerConfig(durable_name="auto_ack", ack_policy=AckPolicy.NONE)
        )
        original_publish = JetStreamContext.publish
        accepted = None

        async def drop_receipt(context: JetStreamContext, *args, **kwargs):
            nonlocal accepted
            accepted = await original_publish(context, *args, **kwargs)
            raise NatsTimeout()

        async with KrytenClient(config(broker)) as client:

            async def publish():
                return await client.publish_jetstream(
                    "fixture.observation",
                    {"value": 1},
                    stream="SYNTHETIC",
                    message_id="synthetic-observation-1",
                )

            with patch.object(JetStreamContext, "publish", drop_receipt):
                with pytest.raises(KrytenTimeoutError, match="same message ID"):
                    await publish()
            receipt = await publish()
            assert accepted is not None and receipt.sequence == accepted.seq
            assert receipt.duplicate and (await js.stream_info("SYNTHETIC")).state.messages == 1
            with pytest.raises(KrytenValidationError, match="explicitly acknowledged"):
                await client.bind_jetstream_consumer("SYNTHETIC", "auto_ack")
            consumer = await client.bind_jetstream_consumer("SYNTHETIC", "worker")
            (first,) = await consumer.fetch()
            assert first.deliveries == 1
            await consumer.close()

        async with KrytenClient(config(broker)) as restarted:
            consumer = await restarted.bind_jetstream_consumer("SYNTHETIC", "worker")
            (redelivered,) = await consumer.fetch()
            assert redelivered.deliveries == 2
            assert redelivered.stream_sequence == first.stream_sequence
            assert redelivered.data == first.data
            await redelivered.ack()
            assert await consumer.fetch(timeout=0.25) == []
            await consumer.close()
    finally:
        await admin.close()


@pytest.mark.asyncio
async def test_mock_consumer_interface() -> None:
    async with MockKrytenClient(config("nats://127.0.0.1:4222")) as client:
        sent = await client.publish_jetstream("fixture", b"test", stream="MOCK", message_id="m1")
        consumer = await client.bind_jetstream_consumer("MOCK", "worker")
        (first,) = await consumer.fetch()
        assert sent.sequence == first.stream_sequence
        await first.nak()
        (retry,) = await consumer.fetch()
        assert retry.deliveries == 2
        await retry.ack()
        assert await consumer.fetch() == []
