"""Companion tests. No browser, no encoder process, no credential, no network.

Run:  python3 -m unittest discover -s C/tests -v
"""
import os
import sys
import time
import unittest

from C import application, policy, program, relay, route, session
from C.encoders.ffmpeg import EncoderConfig, FFmpegEncoder
from C.publishers import ffmpeg_rtmp
from C.relays import generic_rtmp


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def step(self, dt):
        self.t += dt


class PolicyTests(unittest.TestCase):
    def test_accepts_public_https(self):
        self.assertTrue(policy.classify("https://example.org/a.mp4").ok)

    def test_rejects_private_and_numeric(self):
        for url in (
            "https://127.0.0.1/x", "https://10.0.0.5/x", "https://192.168.1.1/",
            "https://[::1]/x", "https://router.local/", "https://box.lan/",
            "https://metadata.google.internal/", "https://8.8.8.8/",
        ):
            self.assertFalse(policy.classify(url).ok, url)

    def test_rejects_non_https_and_ports(self):
        for url in ("http://example.org/", "https://example.org:8443/", "ftp://example.org/"):
            self.assertFalse(policy.classify(url).ok, url)

    def test_rejects_credentials_in_url(self):
        self.assertFalse(policy.classify("https://user:pw@example.org/").ok)

    def test_rejects_control_and_backslash(self):
        self.assertFalse(policy.classify("https://example.org/a\tb").ok)
        self.assertFalse(policy.classify("https://***@10.0.0.1/").ok)

    def test_local_library_needs_the_flag(self):
        url = "file:///media/films/a.mp4"
        self.assertFalse(policy.classify(url).ok)
        self.assertTrue(policy.classify(url, allow_local=True).ok)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.s = session.Session(clock=self.clock)
        self.token = self.s.new_capability().token
        self.seen = []
        for kind in session.ACTIONS:
            self.s.on(kind, lambda arg, k=kind: self.seen.append((k, arg)))

    def test_actions_run_in_order(self):
        self.s.submit("open", "https://example.org/", token=self.token)
        self.s.set_state(session.State.LIVE)
        self.s.submit("play", token=self.token)
        self.assertEqual([k for k, _ in self.seen], ["open", "play"])

    def test_capability_required(self):
        with self.assertRaises(session.Refused):
            self.s.submit("open", "https://example.org/")

    def test_capability_expiry(self):
        self.clock.step(self.s._ttl + 1)
        with self.assertRaises(session.Refused):
            self.s.submit("open", "https://example.org/", token=self.token)

    def test_unknown_action_refused(self):
        with self.assertRaises(session.Refused):
            self.s.submit("Directory", token=self.token)

    def test_navigation_blocked_while_live(self):
        self.s.set_state(session.State.LIVE)
        with self.assertRaises(session.Refused):
            self.s.submit("open", "https://example.org/", token=self.token)
        self.assertEqual(self.seen, [])

    def test_playback_blocked_when_not_live(self):
        with self.assertRaises(session.Refused):
            self.s.submit("play", token=self.token)

    def test_stop_is_reachable_without_capability_and_is_harmless_twice(self):
        self.s.stop()
        self.s.stop()
        self.assertEqual([k for k, _ in self.seen], ["stop"])
        self.assertEqual(self.s.history()[-1].kind, "stop")

    def test_end_ends_the_session_and_refuses_after(self):
        self.s.submit("end", token=self.token)
        self.assertTrue(self.s.stopped)
        self.assertEqual(self.s.state, session.State.ENDED)
        with self.assertRaises(session.Refused):
            self.s.submit("open", "https://example.org/", token=self.token)

    def test_sequence_numbers_increase(self):
        a = self.s.submit("open", "https://example.org/a", token=self.token)
        b = self.s.submit("open", "https://example.org/b", token=self.token)
        self.assertEqual((a.seq, b.seq), (1, 2))

    def test_history_is_bounded(self):
        for i in range(320):
            self.s.submit("reload", token=self.token)
        self.assertLessEqual(len(self.s.history()), 200)


# ------------------------------------------------------------------ doubles


class FakeEncoder:
    def __init__(self):
        self.calls = []
        self.generation = 0
        self.pipe = 7

    def open_media_pipe(self):
        return self.pipe

    def start_card(self):
        self.calls.append("card")
        self.generation += 1

    def attach(self, source):
        self.calls.append("attach:" + source.source_id)
        self.generation += 1

    def detach(self):
        self.calls.append("detach")
        self.generation += 1

    def stop(self):
        self.calls.append("stop")


class ThrowingEncoder(FakeEncoder):
    def stop(self):
        self.calls.append("stop")
        raise RuntimeError("encoder teardown failed")


class FakeProbe:
    def __init__(self, frames=True, audio=True):
        self.frames_ok = frames
        self.audio_ok = audio

    def frames(self):
        return self.frames_ok

    def audio(self):
        return self.audio_ok


class FakeRelay:
    def __init__(self, ready=True, revoke_result=True, events=None, name="relay"):
        self.ready_ok = ready
        self.revoke_result = revoke_result
        self.started = []
        self.stops = 0
        self.revocations = 0
        self.events = events if events is not None else []
        self.name = name
        self._session = route.ViewerSession(
            "cast-1", "https://view.example/cast-1/index.m3u8", 1e18)

    def open(self, profile=None):
        return self._session

    @property
    def session(self):
        return self._session

    def start(self, pipe):
        self.started.append(pipe)
        self.events.append(self.name + ".start")

    def ready(self):
        return self.ready_ok

    def stop(self):
        self.stops += 1
        self.events.append(self.name + ".stop")

    def revoke(self):
        self.revocations += 1
        self.events.append(self.name + ".revoke")
        return self.revoke_result


def a_program(relay_=None, probe=None, encoder=None):
    return program.Program(encoder or FakeEncoder(), relay_ or FakeRelay(),
                           probe or FakeProbe(), ready_timeout=0.2)


class ProgramTests(unittest.TestCase):
    def test_starts_on_the_card_and_reaches_ready(self):
        enc = FakeEncoder()
        p = a_program(encoder=enc)
        p.start()
        self.assertEqual(p.phase, program.Phase.READY)
        self.assertEqual(enc.calls, ["card"])
        self.assertFalse(p.view()["published"], "ready is not publishing")

    def test_start_without_a_probe_is_refused(self):
        p = program.Program(FakeEncoder(), FakeRelay(), probe=None)
        with self.assertRaises(program.ProgramError):
            p.start()
        self.assertEqual(p.phase, program.Phase.IDLE)

    def test_receiver_that_does_not_decode_frames_blocks_ready(self):
        p = a_program(probe=FakeProbe(frames=False))
        with self.assertRaises(program.ProgramError):
            p.start()
        self.assertEqual(p.phase, program.Phase.IDLE)

    def test_receiver_that_decodes_no_audio_blocks_ready(self):
        p = a_program(probe=FakeProbe(audio=False))
        with self.assertRaises(program.ProgramError):
            p.start()
        self.assertEqual(p.phase, program.Phase.IDLE)

    def test_a_publisher_that_is_not_running_blocks_ready(self):
        p = a_program(relay_=FakeRelay(ready=False))
        with self.assertRaises(program.ProgramError):
            p.start()
        self.assertEqual(p.phase, program.Phase.IDLE)

    def test_partial_startup_is_torn_down(self):
        enc = FakeEncoder()
        r = FakeRelay(ready=False)
        p = program.Program(enc, r, FakeProbe())
        with self.assertRaises(program.ProgramError):
            p.start()
        self.assertIn("stop", enc.calls)
        self.assertGreaterEqual(r.stops, 1)
        self.assertEqual(r.revocations, 1)
        self.assertIsNone(p.route_id)

    def test_non_isolated_source_cannot_go_live(self):
        p = a_program()
        p.start()
        with self.assertRaises(program.ProgramError):
            p.go_live(program.MediaSource("s", "file", False))
        self.assertEqual(p.phase, program.Phase.READY)

    def test_live_then_gate_keeps_the_route(self):
        enc = FakeEncoder()
        r = FakeRelay()
        p = program.Program(enc, r, FakeProbe())
        p.start()
        p.go_live(program.MediaSource("s", "file", True, "clip"))
        self.assertTrue(p.gates_open)
        self.assertTrue(p.view()["published"])
        self.assertTrue(p.preview)
        first = p.route_id
        p.gate("title end")
        self.assertEqual(p.phase, program.Phase.READY)
        self.assertFalse(p.gates_open)
        self.assertFalse(p.view()["published"])
        self.assertIsNone(p.source)
        self.assertEqual(p.route_id, first, "the route survives the gate")
        self.assertEqual(enc.calls, ["card", "attach:s", "detach"])

    def test_live_is_refused_when_the_publisher_stopped(self):
        r = FakeRelay()
        p = program.Program(FakeEncoder(), r, FakeProbe(), ready_timeout=0.2)
        p.start()
        r.ready_ok = False
        with self.assertRaises(program.ProgramError):
            p.go_live(program.MediaSource("s", "file", True))
        self.assertNotEqual(p.phase, program.Phase.LIVE)
        self.assertFalse(p.gates_open)
        self.assertFalse(p.view()["published"])

    def test_buffered_media_does_not_report_a_dead_publisher_as_live(self):
        """The reviewed defect: phase live, gates true, published false.

        The probe returns success because buffered media satisfies it, while
        the relay has already stopped being ready. The transition must not
        report a live cast, and the gates must not stay open.
        """
        enc = FakeEncoder()
        r = FakeRelay()
        probe = FakeProbe()
        p = program.Program(enc, r, probe, ready_timeout=0.2)
        p.start()

        def audio_then_die():
            r.ready_ok = False   # the relay died while the probe was running
            return True          # buffered media satisfies the probe

        probe.audio = audio_then_die
        with self.assertRaises(program.ProgramError):
            p.go_live(program.MediaSource("s2", "file", True, "next"))
        self.assertNotEqual(p.phase, program.Phase.LIVE)
        self.assertFalse(p.gates_open)
        self.assertFalse(p.view()["published"])
        self.assertFalse(p.publisher_running)
        self.assertIsNone(p.source)

    def test_a_replaced_route_is_not_reported_as_live(self):
        """A route swapped underneath the transition is not the host's cast."""
        r = FakeRelay()
        p = program.Program(FakeEncoder(), r, FakeProbe(), ready_timeout=0.2)
        p.start()

        def audio_then_replace():
            r._session = route.ViewerSession("other", "https://view.example/other", 1e18)
            return True

        r._probe_audio = audio_then_replace
        probe = FakeProbe()
        probe.audio = audio_then_replace
        p.probe = probe
        with self.assertRaises(program.ProgramError):
            p.go_live(program.MediaSource("s3", "file", True, "next"))
        self.assertNotEqual(p.phase, program.Phase.LIVE)
        self.assertFalse(p.gates_open)

    def test_stop_stops_the_publisher_even_when_encoder_teardown_throws(self):
        events = []

        class Encoder(FakeEncoder):
            def stop(self):
                events.append("encoder.stop")
                raise RuntimeError("encoder teardown failed")

        r = FakeRelay(events=events)
        p = program.Program(Encoder(), r, FakeProbe())
        p.start()
        p.go_live(program.MediaSource("s", "file", True))
        events.clear()
        report = p.stop("host ended it")
        self.assertIn("encoder.stop", events)
        self.assertIn("relay.stop", events)
        self.assertLess(events.index("encoder.stop"), events.index("relay.stop"),
                        "the publisher is stopped after encoder teardown throws")
        self.assertTrue(report.stopped_publisher)
        self.assertEqual(r.revocations, 1)
        self.assertTrue(report.revoked_route)
        self.assertIn("encoder teardown failed", " ".join(report.notes))

    def test_stop_reports_an_unrevoked_route_honestly(self):
        r = FakeRelay(revoke_result=False)
        p = program.Program(FakeEncoder(), r, FakeProbe())
        p.start()
        report = p.stop()
        self.assertFalse(report.revoked_route)
        self.assertIn("route not revoked", program.summarize(report))
        self.assertIn("the viewing route was not revoked", report.notes)

    def test_stop_is_idempotent(self):
        p = a_program()
        p.start()
        first = p.stop()
        second = p.stop()
        self.assertIn("already ended", second.notes)
        self.assertIsInstance(first, program.StopReport)

    def test_recovery_budget_is_bounded(self):
        p = a_program()
        p.start()
        for _ in range(program.Program.MAX_RECOVERY * 2 + 3):
            if p.phase is program.Phase.READY:
                p.fail("again")
            elif p.phase is program.Phase.RECOVERING:
                p.start()
        self.assertEqual(p.phase, program.Phase.ENDED)

    def test_the_reported_reproduction_fails_at_startup(self):
        # A relay with no publisher command used to report Ready, then Live
        # with published=True. It must fail at startup instead.
        profile = relay.RelayProfile("test", "https://view.example/{session}/index.m3u8",
                                     "rtmp://ingest.example/live/{session}", "test", "test")
        r = relay.OperatorRelay(profile, route.RoutePolicy(True, True, True, True),
                                credential=lambda: "k", watchdog=False)
        p = program.Program(FakeEncoder(), r, FakeProbe())
        with self.assertRaises(route.NotConfigured):
            p.start()
        self.assertEqual(p.phase, program.Phase.IDLE)
        self.assertFalse(p.view()["published"])


class RegressionTests(unittest.TestCase):
    def test_dead_publisher_after_recovery_probe(self):
        p=a_program()
        p.start()
        p.fail()
        def die():
            p.route.ready_ok=False
            return True
        p.probe.audio=die
        with self.assertRaises(program.ProgramError):
            p.recover()
        self.assertFalse(p.gates_open)
        self.assertNotEqual(p.phase,program.Phase.READY)

    def test_live_retry_exhaustion_really_tears_down(self):
        p=a_program()
        p.start()
        for i in range(p.MAX_RECOVERY+1):
            p.probe.audio_ok=False
            with self.assertRaises(program.ProgramError):
                p.go_live(program.MediaSource("x","file",True))
            if p.phase==program.Phase.RECOVERING:
                p.probe.audio_ok=True
                p.recover()
        self.assertEqual(p.phase,program.Phase.ENDED)
        self.assertEqual(p.route.revocations,1)
        self.assertIn("stop",p.encoder.calls)
        self.assertTrue(p.stop().revoked_route)
        self.assertEqual(p.route.revocations,1)

    def test_bad_configuration(self):
        from C import companion
        from unittest.mock import patch
        with patch.object(companion,"load",return_value={}):
            self.assertEqual(companion.doctor("bad"),2)
            with self.assertRaises(program.ProgramError):
                companion.build_program("bad")


class RouteTests(unittest.TestCase):
    def test_policy_blocks_enable_without_separation(self):
        with self.assertRaises(route.NotConfigured):
            route.RoutePolicy().enable()

    def test_policy_requires_a_read_only_viewing_grant(self):
        with self.assertRaises(route.NotConfigured):
            route.RoutePolicy(True, True, True).enable()
        route.RoutePolicy(True, True, True, True).enable()

    def test_lab_relay_is_unusable(self):
        lab = relay.LabOnlyRelay()
        with self.assertRaises(route.NotConfigured):
            lab.open(None)
        self.assertFalse(lab.ready())
        self.assertFalse(lab.revoke())

    def test_operator_relay_allocates_per_cast_and_expires(self):
        clock = Clock()
        profile = relay.RelayProfile(
            name="test", view_template="https://view.example/{session}/index.m3u8",
            publish_template="rtmp://ingest.example/live/{session}",
            credential_service="afterglow-test", credential_user="host",
            lifetime=60.0,
        )
        r = relay.OperatorRelay(
            profile, policy=route.RoutePolicy(True, True, True, True), clock=clock,
            credential=lambda: "secret-not-in-argv", watchdog=False,
        )
        a = r.open()
        b = r.open()
        self.assertEqual(a.session_id, b.session_id)
        clock.step(61)
        c = r.open()
        self.assertNotEqual(a.session_id, c.session_id)
        self.assertGreater(c.expires_at, clock.t)

    def test_publish_url_never_reaches_the_session(self):
        clock = Clock()
        profile = relay.RelayProfile(
            name="test", view_template="https://view.example/{session}",
            publish_template="rtmp://ingest.example/live/{session}",
            credential_service="s", credential_user="u",
        )
        r = relay.OperatorRelay(profile, policy=route.RoutePolicy(True, True, True, True),
                                clock=clock, credential=lambda: "k", watchdog=False)
        s = r.open()
        self.assertNotIn("rtmp://", s.view_url)
        self.assertEqual(set(s.__dataclass_fields__), {"session_id", "view_url", "expires_at"})

    def test_no_publisher_means_not_ready(self):
        r = relay.OperatorRelay(relay.RelayProfile("t", "https://v/{session}",
                                                   "rtmp://p/{session}", "s", "u"),
                                policy=route.RoutePolicy(True, True, True, True),
                                credential=lambda: "k", watchdog=False)
        r.open()
        with self.assertRaises(route.NotConfigured):
            r.start(None)

    def test_revocation_retires_the_identifier(self):
        r = relay.OperatorRelay(relay.RelayProfile("t", "https://v/{session}",
                                                   "rtmp://p/{session}", "s", "u"),
                                policy=route.RoutePolicy(True, True, True, True),
                                credential=lambda: "k", watchdog=False)
        first = r.open().session_id
        self.assertFalse(r.revoke(), "no endpoint means no revocation")
        second = r.open().session_id
        self.assertNotEqual(first, second, "a retired identifier is never reused")

    def test_revocation_uses_the_endpoint_when_there_is_one(self):
        seen = []
        r = relay.OperatorRelay(relay.RelayProfile("t", "https://v/{session}",
                                                   "rtmp://p/{session}", "s", "u"),
                                policy=route.RoutePolicy(True, True, True, True),
                                credential=lambda: "k", watchdog=False,
                                revoker=lambda sid: seen.append(sid) or True)
        r.open()
        self.assertTrue(r.revoke())
        self.assertEqual(len(seen), 1)

    def test_watchdog_expires_the_route_without_being_asked(self):
        clock = Clock()
        r = relay.OperatorRelay(relay.RelayProfile("t", "https://v/{session}",
                                                   "rtmp://p/{session}", "s", "u",
                                                   lifetime=30.0),
                                policy=route.RoutePolicy(True, True, True, True),
                                clock=clock, credential=lambda: "k",
                                watchdog=True, watchdog_interval=0.01)
        try:
            r.open()
            clock.step(31)
            deadline = time.time() + 2
            while r.session is not None and time.time() < deadline:
                time.sleep(0.01)
            self.assertIsNone(r.session)
        finally:
            r.close()


class ConfigChannelTests(unittest.TestCase):
    def test_a_frame_round_trips(self):
        key = b"credential"
        frame = relay.config_frame({"push": "rtmp://ingest.example/live/x", "session": "x"}, key)
        read_fd, write_fd = os.pipe()
        os.write(write_fd, frame)
        os.close(write_fd)
        try:
            self.assertEqual(relay.read_config(read_fd, key)["push"],
                             "rtmp://ingest.example/live/x")
        finally:
            os.close(read_fd)

    def test_a_frame_signed_with_another_key_is_refused(self):
        frame = relay.config_frame({"push": "rtmp://ingest.example/live/x"}, b"right")
        read_fd, write_fd = os.pipe()
        os.write(write_fd, frame)
        os.close(write_fd)
        try:
            with self.assertRaises(route.RelayError):
                relay.read_config(read_fd, b"wrong")
        finally:
            os.close(read_fd)

    def test_a_frame_with_a_tampered_body_is_refused(self):
        key = b"credential"
        frame = bytearray(relay.config_frame({"push": "rtmp://good/x"}, key))
        frame[-1] ^= 0x01
        read_fd, write_fd = os.pipe()
        os.write(write_fd, bytes(frame))
        os.close(write_fd)
        try:
            with self.assertRaises(route.RelayError):
                relay.read_config(read_fd, key)
        finally:
            os.close(read_fd)

    def test_the_destination_never_reaches_argv(self):
        captured = {}

        class Proc:
            def poll(self):
                return None

        def spawn(argv, **kwargs):
            captured["argv"] = list(argv)
            captured["kwargs"] = kwargs
            return Proc()

        r = relay.OperatorRelay(relay.RelayProfile(
            "t", "https://view.example/{session}", "rtmp://ingest.example/live/{session}",
            "s", "u", publisher=("afterglow-publisher",)),
            policy=route.RoutePolicy(True, True, True, True),
            credential=lambda: "the-secret", spawn=spawn, watchdog=False)
        r.open()
        r.start(0)
        joined = " ".join(captured["argv"])
        self.assertNotIn("rtmp://", joined)
        self.assertNotIn("the-secret", joined)
        self.assertIn("--credential-fd", joined)
        self.assertIn("--config-fd", joined)
        env = captured["kwargs"]["env"]
        self.assertNotIn("the-secret", " ".join(env.values()))
        self.assertNotIn("rtmp://", " ".join(env.values()))


class EncoderTests(unittest.TestCase):
    def test_the_card_command_generates_video_and_silence(self):
        enc = FFmpegEncoder(EncoderConfig(binary="ffmpeg"))
        command = enc.command(None)
        self.assertIn("lavfi", command)
        self.assertIn("anullsrc", " ".join(command))
        self.assertEqual(command[-1], "pipe:1")

    def test_a_file_source_replaces_the_card(self):
        enc = FFmpegEncoder(EncoderConfig())
        command = enc.command(program.MediaSource("/tmp/clip.mp4", "file", True))
        self.assertIn("/tmp/clip.mp4", command)
        self.assertNotIn("anullsrc", command)

    def test_a_direct_source_is_refused(self):
        enc = FFmpegEncoder(EncoderConfig())
        with self.assertRaises(program.ProgramError):
            enc.command(program.MediaSource("https://example.org/x", "direct", True))


class PublisherTests(unittest.TestCase):
    def _publish(self, credential, signed_with, payload):
        credential_fd, write = os.pipe()
        os.write(write, credential)
        os.close(write)
        config_fd, write = os.pipe()
        os.write(write, relay.config_frame(payload, signed_with))
        os.close(write)
        captured = {}

        def spawn(command, **kwargs):
            captured["command"] = command
            return 0

        status = ffmpeg_rtmp.publish(credential_fd, config_fd, spawn=spawn)
        return status, captured

    def test_a_good_configuration_reaches_ffmpeg(self):
        status, captured = self._publish(b"key", b"key", {"push": "rtmp://ingest.example/live/x"})
        self.assertEqual(status, 0)
        self.assertIn("rtmp://ingest.example/live/x", captured["command"])
        self.assertIn("pipe:0", captured["command"])

    def test_a_tampered_configuration_never_reaches_ffmpeg(self):
        status, captured = self._publish(b"key", b"other", {"push": "rtmp://ingest.example/live/x"})
        self.assertEqual(status, 2)
        self.assertNotIn("command", captured)

    def test_an_empty_credential_is_refused(self):
        status, captured = self._publish(b"", b"", {"push": "rtmp://ingest.example/live/x"})
        self.assertEqual(status, 2)
        self.assertNotIn("command", captured)


class RelayConfigTests(unittest.TestCase):
    """A declaration is not a verification.

    The string "false" is truthy in Python, and a plain RTMP ingest cannot be
    declared encrypted just because a flag says so.
    """

    def _config(self, **overrides):
        config = {
            "name": "test",
            "view_template": "https://view.example/{session}/index.m3u8",
            "publish_template": "rtmps://ingest.example/live/{session}",
            "revoke_template": "https://api.example/sessions/{session}",
            "credential_service": "afterglow",
            "credential_user": "host",
            "publisher": ["python3", "-m", "C.publishers.ffmpeg_rtmp"],
            "policy": {
                "distinct_privileges": True,
                "encrypted_ingestion": True,
                "documented_adapter": True,
                "read_only_view": True,
            },
        }
        config.update(overrides)
        return config

    def test_a_complete_configuration_has_no_problems(self):
        profile, policy_, problems = generic_rtmp.build(self._config())
        self.assertEqual(problems, [])
        self.assertTrue(policy_.missing() == [])

    def test_the_string_false_is_not_a_boolean(self):
        config = self._config()
        config["policy"]["encrypted_ingestion"] = "false"
        _, policy_, problems = generic_rtmp.build(config)
        self.assertTrue(any("JSON boolean" in p for p in problems), problems)
        self.assertFalse(policy_.encrypted_ingestion)

    def test_the_string_true_is_not_a_boolean(self):
        config = self._config()
        config["policy"]["read_only_view"] = "true"
        _, policy_, problems = generic_rtmp.build(config)
        self.assertTrue(any("JSON boolean" in p for p in problems), problems)
        self.assertFalse(policy_.read_only_view)

    def test_plain_rtmp_cannot_be_declared_encrypted(self):
        config = self._config(publish_template="rtmp://ingest.example/live/{session}")
        _, _, problems = generic_rtmp.build(config)
        self.assertTrue(any("plain RTMP" in p for p in problems), problems)

    def test_a_loopback_ingest_may_be_plain(self):
        """The one narrow exception, recognised from the host."""
        config = self._config(publish_template="rtmp://127.0.0.1:19350/{session}")
        _, _, problems = generic_rtmp.build(config)
        self.assertFalse(any("plain RTMP" in p for p in problems), problems)

    def test_an_insecure_revocation_endpoint_is_refused(self):
        config = self._config(revoke_template="http://api.example/sessions/{session}")
        _, _, problems = generic_rtmp.build(config)
        self.assertTrue(any("revocation endpoint must be HTTPS" in p for p in problems),
                        problems)

    def test_a_missing_flag_is_reported(self):
        config = self._config()
        del config["policy"]["documented_adapter"]
        _, policy_, problems = generic_rtmp.build(config)
        self.assertTrue(any("documented_adapter is not set" in p for p in problems),
                        problems)
        self.assertFalse(policy_.documented_adapter)

    def test_a_non_https_view_is_refused(self):
        config = self._config(view_template="http://view.example/{session}/index.m3u8")
        _, _, problems = generic_rtmp.build(config)
        self.assertTrue(any("viewing URL must be HTTPS" in p for p in problems), problems)


class ApplicationTests(unittest.TestCase):
    """The one controller, and the supervision that keeps a cast honest."""

    class FlakyRelay(FakeRelay):
        """Dies once, then comes back. Models a transport blip."""

        def __init__(self):
            FakeRelay.__init__(self)
            self.die_once = False

        def ready(self):
            if self.die_once:
                self.die_once = False
                return False
            return True

    def _app(self, relay_=None, probe=None, encoder=None):
        p = program.Program(encoder or FakeEncoder(), relay_ or FakeRelay(),
                            probe or FakeProbe(), ready_timeout=0.2)
        return application.Application(p, probe or FakeProbe(), source_poll=0.01)

    def test_start_reaches_ready(self):
        app = self._app()
        app.start()
        self.assertEqual(app.status().phase, "ready")

    def test_go_live_publishes(self):
        app = self._app()
        app.start()
        app.go_live(program.MediaSource("s", "file", True, "clip"))
        status = app.status()
        self.assertEqual(status.phase, "live")
        self.assertTrue(status.published)

    def test_supervision_recovers_a_dead_publisher(self):
        r = self.FlakyRelay()
        app = self._app(relay_=r)
        app.start()
        app.go_live(program.MediaSource("s", "file", True, "clip"))
        r.die_once = True       # the transport blips after the cast is live
        status = app.supervise(deadline=time.monotonic() + 0.3)
        self.assertGreaterEqual(status.recovered, 1, status.notes)
        self.assertNotEqual(status.phase, "live", status.notes)

    def test_supervision_stops_when_recovery_cannot_succeed(self):
        r = FakeRelay()
        app = self._app(relay_=r)
        app.start()
        app.go_live(program.MediaSource("s", "file", True, "clip"))
        r.ready_ok = False          # the publisher is gone for good
        status = app.supervise(deadline=time.monotonic() + 0.3)
        self.assertTrue(any("recovery" in n for n in status.notes), status.notes)
        self.assertFalse(status.published)

    def test_supervision_returns_when_the_cast_is_stopped(self):
        app = self._app()
        app.start()
        app.go_live(program.MediaSource("s", "file", True, "clip"))
        app.stop("host ended it")
        status = app.supervise(deadline=time.monotonic() + 0.3)
        self.assertTrue(status.stopped)


class ContinuousEncoderTests(unittest.TestCase):
    """One publisher, many titles."""

    class FakeProc:
        def __init__(self):
            self.stdin = None
            self.stdout = None

        def poll(self):
            return None

    def _encoder(self):
        from C.encoders.continuous import ContinuousConfig, ContinuousEncoder
        return ContinuousEncoder(ContinuousConfig(), workdir="/tmp")

    def test_the_pipe_survives_a_source_change(self):
        """Without this the publisher restarts and the gap returns."""
        self.assertTrue(self._encoder().stable_pipe)

    def test_frame_clock_rejects_fractional_pcm_pairs(self):
        from C.encoders.continuous import ContinuousConfig,ContinuousEncoder
        with self.assertRaises(program.ProgramError):
            ContinuousEncoder(ContinuousConfig(fps=29))

    def test_attach_keeps_the_pipe_and_gate_closes_pending_frames(self):
        from unittest.mock import patch
        enc=self._encoder()
        enc._reader=42
        with patch("C.encoders.continuous.Decoder") as ctor:
            enc.attach(program.MediaSource("a","file",True))
            self.assertEqual(enc.open_media_pipe(),42)
            enc.detach()
            self.assertIsNone(enc._input)
            ctor.return_value.close.assert_called_once()
            self.assertEqual(enc.open_media_pipe(),42)
            self.assertEqual(enc.generation,2)

    def test_a_gate_is_not_queued_behind_a_movie(self):
        enc=self._encoder()
        enc.detach()
        self.assertIsNone(enc._input)
        self.assertFalse(hasattr(enc,"_pending"))

    def test_stop_without_a_process_is_a_no_op(self):
        self._encoder().stop()

    def test_a_non_file_source_is_refused(self):
        from C.program import MediaSource, ProgramError
        enc = self._encoder()
        with self.assertRaises(ProgramError):
            enc.attach(MediaSource("https://example.invalid/x", "url", True, "x"))


class WizardTests(unittest.TestCase):
    """What may be selected, and what each control does."""

    class FakeProgram:
        def __init__(self):
            self.live = []
            self.gates = 0
            self.stops = 0
            self.phase = "idle"
            self.published = False
            self.preview = False

        def start(self):
            self.phase = "ready"

        def go_live(self, source):
            self.live.append(source)
            self.phase = "live"
            self.published = True
            self.preview = True

        def gate(self, reason=""):
            self.gates += 1
            self.phase = "ready"
            self.published = False

        def stop(self):
            from C.program import StopReport
            self.stops += 1
            self.phase = "ended"
            self.published = False
            return StopReport(revoked_route=True)

        def view(self):
            return {"phase": self.phase, "source": None, "gates": True,
                    "preview": self.preview, "published": self.published}

    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        for name in ("one.mp4", "two.mkv", "notes.txt"):
            with open(os.path.join(self.dir, name), "wb") as handle:
                handle.write(b"x" * 16)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def _wizard(self, program=None):
        from C.ui.controller import Wizard
        return Wizard(program or self.FakeProgram(), self.dir)

    def test_only_video_files_in_the_directory_are_listed(self):
        names = [item.label for item in self._wizard().library()]
        self.assertEqual(names, ["one.mp4", "two.mkv"])

    def test_a_symlink_leaving_the_directory_is_not_listed(self):
        outside = os.path.join(os.path.dirname(self.dir), "outside.mp4")
        with open(outside, "wb") as handle:
            handle.write(b"x")
        try:
            os.symlink(outside, os.path.join(self.dir, "link.mp4"))
            names = [item.label for item in self._wizard().library()]
            self.assertNotIn("link.mp4", names)
        finally:
            os.unlink(outside)

    def test_selecting_a_file_outside_the_library_is_refused(self):
        from C.ui.controller import WizardError
        with self.assertRaises(WizardError):
            self._wizard().select("/etc/hostname")

    def test_selecting_does_not_publish(self):
        program = self.FakeProgram()
        wizard = self._wizard(program)
        wizard.select(os.path.join(self.dir, "one.mp4"))
        self.assertEqual(program.live, [])
        self.assertFalse(program.published)

    def test_going_live_without_a_selection_is_refused(self):
        from C.ui.controller import WizardError
        with self.assertRaises(WizardError):
            self._wizard().go_live()

    def test_pause_gates_and_resume_returns_to_the_same_title(self):
        program = self.FakeProgram()
        wizard = self._wizard(program)
        wizard.select(os.path.join(self.dir, "one.mp4"))
        wizard.go_live()
        wizard.pause()
        self.assertEqual(program.gates, 1)
        self.assertFalse(program.published)
        wizard.resume()
        self.assertEqual(len(program.live), 2)
        self.assertEqual(program.live[0].source_id, program.live[1].source_id)

    def test_emergency_stop_stops_and_revokes(self):
        program = self.FakeProgram()
        wizard = self._wizard(program)
        wizard.select(os.path.join(self.dir, "one.mp4"))
        wizard.go_live()
        wizard.emergency_stop()
        self.assertEqual(program.stops, 1)
        self.assertTrue(wizard.status().notes[-1].endswith("revoked=True"))

    def test_a_lost_display_gates_the_cast_and_shows_the_waiting_screen(self):
        from C.sources import IsolationError
        from C.ui.controller import Wizard

        class Gone:
            display = ":99"
            sink = "afterglow.monitor"
            width = 1280
            height = 720
            fps = 30

            def check(self):
                raise IsolationError("the dedicated display :99 is not running")

        program = self.FakeProgram()
        program.phase = "live"
        program.published = True
        state = Wizard(program, self.dir, capture=Gone()).status()
        self.assertTrue(state.waiting)
        self.assertFalse(state.published)
        self.assertEqual(program.gates,1)
        self.assertEqual(state.isolation, "lost")

    def test_going_live_with_a_lost_display_is_refused(self):
        from C.sources import IsolationError
        from C.ui.controller import Wizard, WizardError

        class Gone:
            display = ":99"
            sink = "afterglow.monitor"
            width = 1280
            height = 720
            fps = 30

            def check(self):
                raise IsolationError("gone")

        wizard = Wizard(self.FakeProgram(), self.dir, capture=Gone())
        wizard.select(os.path.join(self.dir, "one.mp4"))
        with self.assertRaises(WizardError):
            wizard.go_live()


class IpcTests(unittest.TestCase):
    """The control channel between the window and the overlay."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def _server(self, handler=None):
        from C.ipc import ControlServer
        seen = []
        def default(command, request):
            seen.append((command, request))
            return {"phase": "ready", "command": command}
        server = ControlServer(self.dir, handler or default)
        server.start()
        self.addCleanup(server.stop)
        return server, seen

    def test_a_valid_call_reaches_the_handler(self):
        from C.ipc import ControlClient
        server, seen = self._server()
        reply = ControlClient(self.dir).call("status")
        self.assertEqual(reply["phase"], "ready")
        self.assertEqual(seen[0][0], "status")

    def test_a_wrong_token_is_refused(self):
        from C.ipc import ControlClient, IpcError
        import C.ipc as ipc
        server, seen = self._server()
        original = ipc.read_token
        ipc.read_token = lambda directory: "wrong"
        try:
            with self.assertRaises(IpcError):
                ControlClient(self.dir).call("status")
        finally:
            ipc.read_token = original
        self.assertEqual(seen, [])
        self.assertEqual(server.refused, 1)

    @unittest.skipIf(sys.platform == "win32", "POSIX permission bits do not apply on Windows NTFS")
    def test_the_directory_and_token_are_private(self):
        from C.ipc import mode_of
        self._server()
        self.assertEqual(mode_of(self.dir), 0o700)
        self.assertEqual(mode_of(os.path.join(self.dir, "token")), 0o600)

    def test_a_command_that_raises_is_reported_not_crashed(self):
        from C.ipc import ControlClient, IpcError
        def boom(command, request):
            raise RuntimeError("the source is gone")
        self._server(boom)
        with self.assertRaises(IpcError) as caught:
            ControlClient(self.dir).call("go_live")
        self.assertIn("the source is gone", str(caught.exception))

    def test_an_unreachable_channel_is_reported(self):
        from C.ipc import ControlClient, IpcError
        from C.ipc import write_token
        write_token(self.dir, "x")
        with self.assertRaises(IpcError):
            ControlClient(self.dir).call("status")


class LifecycleTests(unittest.TestCase):
    """One instance, a clean shutdown, and session end."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_a_second_instance_is_refused(self):
        from C.lifecycle import Lifecycle, LifecycleError
        first = Lifecycle(self.dir)
        first.acquire()
        self.addCleanup(first.release)
        second = Lifecycle(self.dir)
        with self.assertRaises(LifecycleError):
            second.acquire()

    def test_releasing_lets_the_next_one_start(self):
        from C.lifecycle import Lifecycle
        first = Lifecycle(self.dir)
        first.acquire()
        first.release()
        second = Lifecycle(self.dir)
        second.acquire()
        self.addCleanup(second.release)
        self.assertTrue(second.held)

    def test_a_stale_lock_file_does_not_block_the_next_start(self):
        from C.lifecycle import Lifecycle
        open(os.path.join(self.dir, "afterglow.lock"), "w").close()
        lifecycle = Lifecycle(self.dir)
        lifecycle.acquire()
        self.addCleanup(lifecycle.release)
        self.assertTrue(lifecycle.held)

    def test_request_end_is_visible(self):
        from C.lifecycle import Lifecycle
        lifecycle = Lifecycle(self.dir)
        self.assertFalse(lifecycle.ending)
        lifecycle.request_end()
        self.assertTrue(lifecycle.ending)

    @unittest.skipIf(sys.platform == "win32", "os.kill(SIGTERM) hard-kills on Windows")
    def test_sigterm_runs_the_teardown(self):
        """In a child, so the signal cannot take the test runner with it."""
        import subprocess
        import sys as _sys
        script = (
            "import sys; sys.path.insert(0, %r)\n"
            "from C.lifecycle import Lifecycle\n"
            "life = Lifecycle(%r)\n"
            "life.acquire()\n"
            "life.install(lambda name: open(%r, 'w').write(name))\n"
            "import os, signal, time\n"
            "os.kill(os.getpid(), signal.SIGTERM)\n"
            "time.sleep(5)\n"
        ) % (os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
             self.dir, os.path.join(self.dir, "teardown.txt"))
        subprocess.run([_sys.executable, "-c", script], timeout=30)
        with open(os.path.join(self.dir, "teardown.txt")) as handle:
            self.assertEqual(handle.read().strip(), "SIGTERM")

    @unittest.skipUnless(sys.platform == "win32", "Windows SetConsoleCtrlHandler test")
    def test_win32_console_ctrl_runs_teardown(self):
        """CTRL_BREAK_EVENT in a child process group invokes SetConsoleCtrlHandler teardown."""
        import signal
        import subprocess
        import sys as _sys
        import time as _time
        ready_file = os.path.join(self.dir, "ready.txt")
        out_file = os.path.join(self.dir, "teardown.txt")
        script = (
            "import os, sys, time; sys.path.insert(0, %r)\n"
            "from C.lifecycle import Lifecycle\n"
            "life = Lifecycle(%r)\n"
            "life.acquire()\n"
            "life.install(lambda name: open(%r, 'w').write(name))\n"
            "open(%r, 'w').write('ready')\n"
            "end = time.monotonic() + 10\n"
            "while time.monotonic() < end and not life.ending:\n"
            "    time.sleep(0.05)\n"
            "life.restore(); life.release()\n"
        ) % (os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
             self.dir, out_file, ready_file)
        proc = subprocess.Popen(
            [_sys.executable, "-c", script],
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        try:
            deadline = _time.monotonic() + 10
            while _time.monotonic() < deadline and not os.path.exists(ready_file):
                _time.sleep(0.05)
            self.assertTrue(os.path.exists(ready_file))
            os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
            proc.wait(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
        with open(out_file) as handle:
            self.assertEqual(handle.read().strip(), "CTRL_BREAK_EVENT")


class PublisherLeakTests(unittest.TestCase):
    """The destination carries a credential, so its text is not a diagnostic."""

    def test_the_worker_discards_ffmpeg_stderr(self):
        """ffmpeg prints the destination on failure. That text must not escape."""
        import os
        import sys
        from C.publishers import ffmpeg_rtmp
        read_fd, write_fd = os.pipe()
        saved = os.dup(2)
        os.dup2(write_fd, 2)
        try:
            ffmpeg_rtmp._run(
                [sys.executable, "-c",
                 "import sys; sys.stderr.write('rtmp://h/p?pass=SECRET\\n')"], {})
        finally:
            os.dup2(saved, 2)
            os.close(saved)
            os.close(write_fd)
        captured = os.read(read_fd, 4096)
        os.close(read_fd)
        self.assertNotIn(b"SECRET", captured)

    def test_the_worker_still_reports_failure_by_status(self):
        import sys
        from C.publishers import ffmpeg_rtmp
        code = ffmpeg_rtmp._run(
            [sys.executable, "-c", "import sys; sys.exit(3)"], {})
        self.assertEqual(code, 3)


class BrowserReasonTests(unittest.TestCase):
    """A refusal must say why, and the script must still parse."""

    def test_every_reason_the_page_can_send_has_words(self):
        import re
        from C.browser import _BEGIN, _REASONS
        sent = set(re.findall(r'reason:"([a-z_]+)"', _BEGIN))
        self.assertTrue(sent, "the page sends no reasons")
        missing = sent - set(_REASONS)
        self.assertEqual(missing, set(), "reasons without words: %s" % sorted(missing))

    def test_a_hidden_video_does_not_disqualify_the_page(self):
        from C.browser import _BEGIN
        # The old script required exactly one video in the DOM. A page with a
        # hidden preload element beside the real player must still be eligible.
        self.assertIn("eligible.length === 0", _BEGIN)
        self.assertNotIn("list.length!==1", _BEGIN)

    def test_the_capture_script_parses(self):
        """A malformed script fails at capture time, in a browser, invisibly."""
        import os
        import shutil
        import subprocess
        import tempfile
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        from C.browser import _BEGIN
        handle = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
        try:
            handle.write("globalThis.probe = " + _BEGIN + ";\n")
            handle.close()
            result = subprocess.run([node, "--check", handle.name],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        finally:
            os.unlink(handle.name)

    def test_the_runtime_gates_survive_capture(self):
        """A gate that exists only in _BEGIN dies on the next frame."""
        from C.browser import _BEGIN
        for gate in ("v.mediaKeys", "v.srcObject", "initialCount", "injected"):
            self.assertIn(gate, _BEGIN, gate + " is not gated during capture")

    def test_a_newly_injected_video_stops_the_capture(self):
        """A surface that appears mid-cast was never agreed to be shared."""
        from C.browser import _BEGIN
        self.assertIn("querySelectorAll(\"video\").length > initialCount", _BEGIN)

    def test_a_second_playing_video_stops_the_capture(self):
        from C.browser import _BEGIN
        self.assertIn("x !== v && !x.paused && !x.ended", _BEGIN)

    def test_tab_capture_extension_is_valid_and_deterministic(self):
        import json
        import shutil
        import subprocess
        from C.browser import _extension_dir, _extension_id, _REASONS
        ext_dir = _extension_dir()
        manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertIn("tabCapture", manifest["permissions"])
        self.assertIn("offscreen", manifest["permissions"])
        ext_id = _extension_id(ext_dir)
        self.assertEqual(len(ext_id), 32)
        self.assertTrue(all("a" <= c <= "p" for c in ext_id), ext_id)
        self.assertIn("fullscreen_required", _REASONS)
        self.assertIn("tab_capture_failed", _REASONS)
        node = shutil.which("node")
        if node is not None:
            for js_name in ("bg.js", "offscreen.js"):
                res = subprocess.run([node, "--check", str(ext_dir / js_name)],
                                     capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stderr)

    def test_alt_port_policy_allows_public_high_ports_only(self):
        host_hi = "https://" + "media.example.org:8443/stream.m3u8"
        host_lo = "https://" + "media.example.org:22/stream.m3u8"
        local_hi = "https://" + "127.0.0.1:8443/stream.m3u8"
        plain_hi = "http://" + "media.example.org:8443/stream.m3u8"
        self.assertFalse(policy.classify(host_hi).ok)
        self.assertTrue(policy.classify(host_hi, allow_alt_port=True).ok)
        self.assertFalse(policy.classify(host_lo, allow_alt_port=True).ok)
        self.assertFalse(policy.classify(local_hi, allow_alt_port=True).ok)
        self.assertFalse(policy.classify(plain_hi, allow_alt_port=True).ok)

    def test_normalize_url_prefixes_bare_domains(self):
        from C.ui.web import _normalize_url
        self.assertEqual(_normalize_url("example.org/watch"), "https://" + "example.org/watch")
        self.assertEqual(_normalize_url("https://" + "example.org/a"), "https://" + "example.org/a")
        self.assertEqual(_normalize_url("http://" + "example.org/a"), "http://" + "example.org/a")
        self.assertEqual(_normalize_url("  "), "")

    def test_capture_stream_security_error_returns_cross_origin(self):
        """A cross-origin <video>.captureStream() throws in Chromium; it must not escape _BEGIN."""
        import json
        import shutil
        import subprocess
        from C.browser import _BEGIN
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        harness = r"""
const video = {
  readyState: 4,
  videoWidth: 1280,
  videoHeight: 720,
  paused: false,
  ended: false,
  mediaKeys: null,
  currentSrc: "https://cdn.example.invalid/clip.webm",
  srcObject: null,
  getBoundingClientRect() { return {width: 1280, height: 720}; },
  getClientRects() { return [{}]; },
  captureStream() { throw new DOMException("Cross-origin media blocked", "SecurityError"); },
};
let recorderBuilt = false;
globalThis.MediaRecorder = function() { recorderBuilt = true; throw new Error("must not construct"); };
globalThis.document = {
  querySelectorAll(sel) { return sel === "video" ? [video] : []; },
  fullscreenElement: {tagName: "VIDEO"},
};
(async () => {
  const result = await (%s);
  process.stdout.write(JSON.stringify({result, recorderBuilt}));
})().catch(err => { console.error(err); process.exit(2); });
""" % _BEGIN
        proc = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["result"], {"ok": False, "reason": "cross_origin"})
        self.assertFalse(data["recorderBuilt"], "MediaRecorder started despite captureStream refusal")

    def test_cross_origin_reason_gates_fullscreen_and_uses_tab_capture_with_cdp(self):
        """_record must route cross_origin through fullscreen gate + _service_worker(cdp=cdp)."""
        import threading
        from types import SimpleNamespace
        from unittest.mock import patch
        from C.browser import Browser, BrowserConfig, ElementCapture, PrivateWindow, _REASONS

        class FakeCDP:
            def __init__(self):
                self.sent = []
            def send(self, method, params=None):
                self.sent.append((method, params))
                if method == "Page.getFrameTree":
                    return {"frameTree": {"frame": {"id": "F1"}}}
                if method == "Page.createIsolatedWorld":
                    return {"executionContextId": 11}
                if method == "Runtime.evaluate":
                    if params["expression"] == "() => globalThis.agStopCapture()":
                        return {"result": {"value": {}}}
                    return {"result": {"value": {"ok": False, "reason": "cross_origin"}}}
                return {}
            def detach(self):
                pass

        class FakeSW:
            def __init__(self):
                self.calls = []
            def evaluate(self, code, arg=None):
                self.calls.append(code)
                if "agStartCapture" in code:
                    return {"ok": True}
                if "agReadPacket" in code:
                    return {"done": True}
                return {"ok": True}

        class FakeContext:
            def __init__(self):
                self.cdp = FakeCDP()
            def new_cdp_session(self, page):
                return self.cdp

        class FakeBrowser:
            def __init__(self):
                self.config = BrowserConfig()
                self._context = FakeContext()
                self._page = SimpleNamespace(url="https://host.example.com/", wait_for_timeout=lambda ms: None)
                self._generation = 1
                self._popup_kills_capture = True
                self.sw = FakeSW()
                self.service_worker_args = None
            def _service_worker(self, cdp=None):
                self.service_worker_args = cdp
                return self.sw

        for fullscreen, expect_ok in ((False, False), (True, True)):
            pw = PrivateWindow()
            fb = FakeBrowser()
            pw.browser = fb
            guard = ElementCapture()
            guard.connected.set()
            probe = {"fullscreen": fullscreen, "eligible": 1, "playing": 1, "drm": False}
            with patch("C.browser._inspect_frames", return_value=probe):
                try:
                    pw._record(guard, threading.Event())
                finally:
                    # fds are closed by _record's finally; do not double-close.
                    pw.pool.shutdown(wait=False, cancel_futures=True)
            if not expect_ok:
                self.assertEqual(guard.reason, "fullscreen_required")
                self.assertIsNone(fb.service_worker_args)
                self.assertEqual(fb.sw.calls, [])
            else:
                self.assertEqual(guard.reason, "")
                self.assertEqual(pw.problem, "")
                self.assertIs(fb.service_worker_args, fb._context.cdp,
                              "_service_worker must receive the existing page CDP session")
                self.assertTrue(any("agStartCapture" in c for c in fb.sw.calls))
                self.assertTrue(any("agStopCapture" in c for c in fb.sw.calls))
            self.assertTrue(guard.done.is_set())
        self.assertIn("fullscreen_required", _REASONS)

    def test_service_worker_wakes_via_cdp_and_detaches_only_owned_session(self):
        from unittest.mock import MagicMock
        from C.browser import Browser, BrowserConfig
        from types import SimpleNamespace
        ext_id = "abcdefghijklmnopabcdefghijklmnop"
        prefix = "chrome-extension://%s/" % ext_id
        worker = MagicMock()
        worker.url = prefix + "bg.js"

        def make_session(initially_running=False):
            state = {"started": initially_running}
            sent = []
            session = MagicMock()
            def send(method, params=None):
                sent.append((method, params))
                if method == "ServiceWorker.startWorker":
                    state["started"] = True
                if method == "Target.getTargets":
                    return {"targetInfos": (
                        [{"type": "service_worker", "url": worker.url}] if state["started"] else []
                    )}
                return {}
            session.send.side_effect = send
            session._sent = sent
            return session

        # Warm path: worker already in context and running -> no startWorker needed.
        b = Browser(BrowserConfig())
        b._ext_id = ext_id
        b._page = SimpleNamespace(is_closed=lambda: False)
        b._context = MagicMock()
        b._context.service_workers = [worker]
        cdp = make_session(initially_running=True)
        self.assertIs(b._service_worker(cdp=cdp), worker)
        self.assertFalse(any(m == "ServiceWorker.startWorker" for m, _ in cdp._sent))

        # Stopped/absent worker in context.service_workers -> CDP startWorker + wake.
        b._context.service_workers = []
        def wait_for_event(event, predicate=None, timeout=None):
            # Simulate worker reappearing after CDP wake.
            b._context.service_workers = [worker]
            return worker
        b._context.wait_for_event.side_effect = wait_for_event
        cdp2 = make_session()
        self.assertIs(b._service_worker(cdp=cdp2), worker)
        self.assertIn(("ServiceWorker.enable", None), cdp2._sent)
        self.assertIn(("ServiceWorker.startWorker", {"scopeURL": prefix}), cdp2._sent)
        cdp2.detach.assert_not_called()

        # cdp=None creates and detaches a short-lived session, and tolerates
        # wait_for_event timing out when Playwright reuses the worker handle.
        own = make_session()
        b._context.new_cdp_session.return_value = own
        b._context.wait_for_event.side_effect = TimeoutError("no new event")
        b._context.service_workers = []
        def timed_out(event, predicate=None, timeout=None):
            b._context.service_workers = [worker]
            raise TimeoutError("no new event")
        b._context.wait_for_event.side_effect = timed_out
        self.assertIs(b._service_worker(), worker)
        own.detach.assert_called_once()

    def test_extension_ids_and_on_request_allowlist(self):
        import base64
        import hashlib
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        from C.browser import Browser, BrowserConfig, _extension_id, _extension_id_for_dir, _extension_dir

        with tempfile.TemporaryDirectory() as tmp:
            keyless = Path(tmp) / "keyless"
            keyless.mkdir()
            (keyless / "manifest.json").write_text(json.dumps({"manifest_version": 3, "name": "extra", "version": "1"}))
            keyless_id = _extension_id_for_dir(keyless)
            expected = hashlib.sha256(str(keyless.resolve()).encode("utf-8")).hexdigest()[:32]
            expected = "".join(chr(ord("a") + int(c, 16)) for c in expected)
            self.assertEqual(keyless_id, expected)
            self.assertEqual(len(keyless_id), 32)
            self.assertTrue(all("a" <= ch <= "p" for ch in keyless_id))

            # With a manifest key, the key (not the path) determines the ID.
            keyed = Path(tmp) / "keyed-copy"
            keyed.mkdir()
            bundled_manifest = json.loads((_extension_dir() / "manifest.json").read_text(encoding="utf-8"))
            (keyed / "manifest.json").write_text(json.dumps({"key": bundled_manifest["key"]}))
            keyed_id = _extension_id_for_dir(keyed)
            self.assertEqual(keyed_id, _extension_id(_extension_dir()))

            b = Browser(BrowserConfig(extensions=(str(keyless),)))
            b._ext_id = _extension_id(_extension_dir())
            b._allowed_ext_ids = {b._ext_id, keyless_id}

            def check(url):
                route = MagicMock()
                req = MagicMock()
                req.url = url
                req.resource_type = "other"
                with patch("C.browser.socket.getaddrinfo", return_value=[(None, None, None, None, ("93.184.216.34", 443))]):
                    b._on_request(route, req)
                return route

            for good in (keyless_id, keyed_id, b._ext_id):
                r = check("chrome-extension://%s/asset.js" % good)
                r.continue_.assert_called_once()
                r.abort.assert_not_called()

            unknown = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
            self.assertNotIn(unknown, b._allowed_ext_ids)
            bad = check("chrome-extension://%s/asset.js" % unknown)
            bad.continue_.assert_not_called()
            bad.abort.assert_called_once_with("blockedbyclient")
            self.assertEqual(b._blocked, 1)

    def test_start_populates_allowed_extension_ids_from_config_and_env(self):
        import json
        import sys
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch
        from C.browser import Browser, BrowserConfig, _extension_dir, _extension_id_for_dir

        with tempfile.TemporaryDirectory() as tmp:
            d1 = Path(tmp) / "ext1"
            d2 = Path(tmp) / "ext2"
            for d in (d1, d2):
                d.mkdir()
                (d / "manifest.json").write_text(json.dumps({"manifest_version": 3, "name": d.name}))
            fake_ctx = MagicMock()
            fake_page = MagicMock()
            fake_ctx.pages = [fake_page]
            fake_pw = MagicMock()
            fake_pw.chromium.launch_persistent_context.return_value = fake_ctx
            fake_sync = MagicMock()
            fake_sync.sync_playwright.return_value.start.return_value = fake_pw
            with patch.dict(sys.modules, {"playwright": MagicMock(), "playwright.sync_api": fake_sync}), \
                 patch.dict("os.environ", {"AFTERGLOW_EXTENSIONS": str(d2)}):
                b = Browser(BrowserConfig(extensions=(str(d1),)))
                b.start()
            self.assertIn(_extension_id_for_dir(_extension_dir()), b._allowed_ext_ids)
            self.assertIn(_extension_id_for_dir(d1), b._allowed_ext_ids)
            self.assertIn(_extension_id_for_dir(d2), b._allowed_ext_ids)

    def test_blob_alt_port_and_dns_ttl_cache_fail_closed(self):
        import socket
        from unittest.mock import MagicMock, patch
        from C.browser import Browser, BrowserConfig

        b = Browser(BrowserConfig())
        b._ext_id = ""

        def run(url, resource_type="script"):
            route = MagicMock()
            req = MagicMock()
            req.url = url
            req.resource_type = resource_type
            b._on_request(route, req)
            return route

        # Alt-port blob:https:// is permitted.
        r = run("blob:https://cdn.example.com:8443/550e8400-e29b-41d4-a716-446655440000", "other")
        r.continue_.assert_called_once()
        r.abort.assert_not_called()
        # Low or local alt-port blob is refused.
        r = run("blob:https://127.0.0.1:8443/550e8400-e29b-41d4-a716-446655440000", "other")
        r.abort.assert_called_once_with("blockedbyclient")

        # Global IP DNS check cached per (host, port), expires after TTL.
        global_ips = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 8443))]
        local_ips = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.50", 8443))]
        with patch("C.browser.socket.getaddrinfo", return_value=global_ips) as gai:
            r1 = run("https://cdn.example.com:8443/seg1.m4s")
            r2 = run("https://cdn.example.com:8443/seg2.m4s")
            self.assertEqual(gai.call_count, 1, "second request should reuse verified DNS verdict")
            r1.continue_.assert_called_once()
            r2.continue_.assert_called_once()
            # Expire cache entry -> resolver consulted again.
            for k in list(b._dns_cache):
                b._dns_cache[k] = 0.0
            run("https://cdn.example.com:8443/seg3.m4s")
            self.assertEqual(gai.call_count, 2, "expired DNS cache entry was not re-resolved")

        # Non-global answer fails closed and is never cached.
        with patch("C.browser.socket.getaddrinfo", return_value=local_ips) as gai_local:
            for _ in range(2):
                r = run("https://rebind.example.com:8443/x.m4s")
                r.abort.assert_called_once_with("blockedbyclient")
                r.continue_.assert_not_called()
            self.assertEqual(gai_local.call_count, 2)
        # DNS failure fails closed and is never cached.
        with patch("C.browser.socket.getaddrinfo", side_effect=socket.gaierror("nxdomain")) as gai_err:
            for _ in range(2):
                r = run("https://missing.example.com/seg.m4s")
                r.abort.assert_called_once_with("blockedbyclient")
            self.assertEqual(gai_err.call_count, 2)
        # Cache stays bounded.
        with patch("C.browser.socket.getaddrinfo", return_value=global_ips):
            for i in range(1200):
                self.assertTrue(b._dns_global_allowed("h%d.example.com" % i, 443))
            self.assertLessEqual(len(b._dns_cache), 1024)

    def test_private_window_url_reuse_file_boundary_and_external_close(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from C.browser import PrivateWindow

        class FakeBrowser:
            instances = []
            def __init__(self, config):
                self.config = config
                self.closed = False
                self.page_closed = False
                self.urls = []
                self.starts = 0
                self._page = SimpleNamespace(
                    is_closed=lambda: self.page_closed,
                    route=lambda *a, **k: None,
                    goto=lambda *a, **k: None,
                    wait_for_function=lambda *a, **k: None,
                )
                FakeBrowser.instances.append(self)
            def start(self):
                self.starts += 1
            def is_open(self):
                return not self.closed and not self.page_closed
            def open_url(self, url):
                self.urls.append(url)
            def close(self):
                self.closed = True

        pw = PrivateWindow()
        with patch("C.browser.Browser", FakeBrowser), patch.object(pw.pool, "submit", return_value=None):
            u1, u2 = "https://one.example.com/", "https://two.example.com/watch"
            pw._open(u1, None)
            first = pw.browser
            self.assertTrue(pw.is_open())
            self.assertEqual(first.urls, [u1])

            # Web URL -> Web URL reuses the live browser instance (cookies kept).
            pw._open(u2, None)
            self.assertIs(pw.browser, first)
            self.assertFalse(first.closed)
            self.assertEqual(first.urls, [u1, u2])
            self.assertEqual(len(FakeBrowser.instances), 1)

            # Switching to local library preview relaunches.
            pw._open(None, "/tmp/film.webm")
            second = pw.browser
            self.assertIsNot(second, first)
            self.assertTrue(first.closed)
            self.assertTrue(pw._preview_is_file)

            # Switching back from file preview to web relaunches (no route leak).
            pw._open(u1, None)
            third = pw.browser
            self.assertIsNot(third, second)
            self.assertTrue(second.closed)
            self.assertFalse(pw._preview_is_file)

            # Web -> Web again reuses the current instance.
            pw._open(u2, None)
            self.assertIs(pw.browser, third)

            # Manual close of Chromium is detected by is_open() and forces relaunch.
            third.page_closed = True
            self.assertFalse(pw.is_open())
            pw._open(u1, None)
            fourth = pw.browser
            self.assertIsNot(fourth, third)
            self.assertTrue(pw.is_open())
        pw.pool.shutdown(wait=False, cancel_futures=True)

    def test_bounded_pipe_write_and_close_teardown_under_cancel(self):
        import os
        import time
        from C.browser import ElementCapture, PrivateWindow

        pw = PrivateWindow()
        guard = ElementCapture()
        pw.active = guard
        os.set_blocking(guard.writer, False)
        # Fill the OS pipe completely while nobody reads from the reader end.
        try:
            while True:
                os.write(guard.writer, b"x" * 65536)
        except BlockingIOError:
            pass

        done_result = []
        import threading
        t = threading.Thread(target=lambda: done_result.append(pw._write_chunk(guard, b"y" * 262144)), daemon=True)
        t0 = time.monotonic()
        t.start()
        time.sleep(0.1)
        self.assertTrue(t.is_alive(), "writer should be waiting on a full pipe")
        # Simulate Decoder.close() calling guard.cancel() while writer is stalled.
        guard.cancel()
        t.join(1.0)
        self.assertFalse(t.is_alive(), "_write_chunk did not stop promptly on cancel()")
        self.assertEqual(done_result, [False])
        self.assertLess(time.monotonic() - t0, 1.5)

        # PrivateWindow.close() must complete quickly (never hit the 10s timeout).
        class SlowishBrowser:
            def is_open(self):
                return True
            _page = type("P", (), {"is_closed": staticmethod(lambda: False)})()
            def close(self):
                time.sleep(0.05)
        pw.browser = SlowishBrowser()
        start = time.monotonic()
        pw.close()  # must not raise TimeoutError
        self.assertLess(time.monotonic() - start, 3.0)
        self.assertIsNone(pw.browser)
        # Pipe fds must be closed by teardown (close() in _record, or already closed).
        # Our synthetic writer task did not close them; close cleanly here.
        for fd in (guard.writer, guard.reader):
            try:
                os.close(fd)
            except OSError:
                pass

    def test_record_survives_missing_os_set_blocking_on_windows(self):
        """Windows Python has no os.set_blocking; _record must not raise AttributeError."""
        import base64
        import threading
        from types import SimpleNamespace
        from unittest.mock import patch
        from C.browser import BrowserConfig, ElementCapture, PrivateWindow

        class FakeCDP:
            def send(self, method, params=None):
                if method == "Page.getFrameTree":
                    return {"frameTree": {"frame": {"id": "F"}}}
                if method == "Page.createIsolatedWorld":
                    return {"executionContextId": 3}
                if method == "Runtime.evaluate":
                    return {"result": {"value": {"ok": False, "reason": "cross_origin"}}}
                return {}
            def detach(self):
                pass

        class FakeSW:
            def __init__(self):
                self.reads = 0
            def evaluate(self, code, arg=None):
                if "agStartCapture" in code:
                    return {"ok": True}
                if "agReadPacket" in code:
                    self.reads += 1
                    if self.reads == 1:
                        return {"done": False, "chunk": base64.b64encode(b"chunk-one").decode("ascii")}
                    return {"done": True}
                return {"ok": True}

        class FakeBrowser:
            def __init__(self):
                self.config = BrowserConfig()
                self._context = SimpleNamespace(new_cdp_session=lambda p: FakeCDP())
                self._page = SimpleNamespace(url="https://host.example.com/", wait_for_timeout=lambda ms: None)
                self._generation = 0
                self._popup_kills_capture = True
                self.sw = FakeSW()
            def _service_worker(self, cdp=None):
                return self.sw

        pw = PrivateWindow()
        pw.browser = FakeBrowser()
        guard = ElementCapture()
        guard.connected.set()
        probe = {"fullscreen": True, "eligible": 1, "playing": 1, "drm": False}

        import os
        had_set_blocking = hasattr(os, "set_blocking")
        saved = getattr(os, "set_blocking", None)
        try:
            if had_set_blocking:
                delattr(os, "set_blocking")
            self.assertFalse(hasattr(os, "set_blocking"))
            with patch("C.browser._inspect_frames", return_value=probe):
                pw._record(guard, threading.Event())
        finally:
            if had_set_blocking:
                os.set_blocking = saved
        self.assertEqual(pw.problem, "", "missing os.set_blocking aborted capture")
        self.assertEqual(guard.reason, "")
        self.assertTrue(guard.done.is_set())
        self.assertGreaterEqual(pw.browser.sw.reads, 1)
        pw.pool.shutdown(wait=False, cancel_futures=True)

    def test_write_chunk_uses_small_windows_slices_and_is_open_pure_flags(self):
        import os
        from unittest.mock import patch
        from C.browser import Browser, BrowserConfig, ElementCapture, PrivateWindow

        pw = PrivateWindow()
        guard = ElementCapture()
        sizes = []

        def fake_write(fd, buf):
            sizes.append(len(buf))
            return len(buf)

        try:
            with patch.object(os, "name", "nt"), patch("os.write", side_effect=fake_write):
                self.assertTrue(pw._write_chunk(guard, b"z" * 10000))
        finally:
            for fd in (guard.writer, guard.reader):
                try:
                    os.close(fd)
                except OSError:
                    pass
        self.assertTrue(sizes, "no writes issued")
        self.assertLessEqual(max(sizes), 4096, "Windows write slice exceeded 4096 bytes")
        self.assertEqual(sum(sizes), 10000)

        # is_open() and PrivateWindow.is_open() read only pure Python flags.
        b = Browser(BrowserConfig())
        b._context = object()
        class NoTouchPage:
            def __getattr__(self, name):
                raise AssertionError("is_open touched Playwright Page attribute: " + name)
        b._page = NoTouchPage()
        b._page_closed = False
        self.assertTrue(b.is_open())
        b._on_main_page_close()
        self.assertFalse(b.is_open())

        class FlagOnlyBrowser:
            _page = NoTouchPage()
            def __init__(self, flag):
                self.flag = flag
            def is_open(self):
                return self.flag
        pw.browser = FlagOnlyBrowser(True)
        self.assertTrue(pw.is_open())
        pw.browser.flag = False
        self.assertFalse(pw.is_open())

    def test_record_finally_closes_pipe_fds_and_cancels_guard(self):
        """After _record exits, neither pipe fd remains open to leak/hang a reader."""
        import os
        import threading
        from unittest.mock import patch
        from C.browser import ElementCapture, PrivateWindow

        class FakeCDP:
            def send(self, method, params=None):
                if method == "Page.getFrameTree":
                    return {"frameTree": {"frame": {"id": "F"}}}
                if method == "Page.createIsolatedWorld":
                    return {"executionContextId": 3}
                if method == "Runtime.evaluate":
                    return {"result": {"value": {"ok": False, "reason": "no_audio"}}}
                return {}
            def detach(self):
                pass

        class FakeBrowser:
            def __init__(self):
                self._context = type("C", (), {"new_cdp_session": lambda self, p: FakeCDP()})()
                self._page = type("P", (), {"frames": []})()
                self._generation = 0
                self._popup_kills_capture = True
            def _service_worker(self, cdp=None):
                raise AssertionError("no_audio on cross_origin fallback with 0 videos must refuse before SW")

        pw = PrivateWindow()
        fb = FakeBrowser()
        pw.browser = fb
        guard = ElementCapture()
        w_fd, r_fd = guard.writer, guard.reader
        probe = {"fullscreen": True, "eligible": 0, "playing": 0, "drm": False}
        with patch("C.browser._inspect_frames", return_value=probe):
            pw._record(guard, threading.Event())
        self.assertTrue(guard.done.is_set())
        for fd in (w_fd, r_fd):
            with self.assertRaises(OSError):
                os.fstat(fd)
        pw.pool.shutdown(wait=False, cancel_futures=True)


class _FakeRoute:
    session = None


class _FakeProgram:
    def __init__(self):
        import threading
        self.route = _FakeRoute()
        self.cancel = threading.Event()


class _FakeStatus:
    notes: list = []
    recovered = 0


class _FakeController:
    """What the window touches. No encoder, no relay, no network."""

    def __init__(self):
        self.program = _FakeProgram()

    def view(self):
        return {"phase": "idle", "source": None}

    def status(self):
        return _FakeStatus()

    def close(self):
        pass


class WindowGatingTests(unittest.TestCase):
    """A button that cannot work must not look like one that can (web console)."""

    def _make(self, library, controller=None):
        from unittest.mock import patch
        from C.ui import web as web_module
        ctrl = controller or _FakeController()
        patcher = patch.object(web_module, "create_application", lambda path: ctrl)
        patcher.start()
        self.addCleanup(patcher.stop)
        session = web_module.HostSession("companion.json", library)
        self.addCleanup(session.teardown)
        return session, ctrl

    def test_a_url_and_a_bare_parameter_are_both_redacted(self):
        from C.ui.web import _safe
        self.assertEqual(_safe("refused: https://h/x?pass=abc"), "refused: [redacted]")
        self.assertEqual(_safe("could not publish pass=hunter2 now"),
                         "could not publish pass=[redacted] now")

    def test_an_exception_and_a_note_are_treated_the_same(self):
        from C.ui.web import _safe
        self.assertEqual(_safe(ValueError("no sink")), "no sink")
        self.assertEqual(_safe("no sink"), "no sink")

    def test_the_refresh_button_rebuilds_the_library(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as library:
            for name in ("one.mp4", "two.mp4"):
                open(os.path.join(library, name), "w").close()
            session, _ = self._make(library)
            self.assertEqual(len(session.files), 2, [f.label for f in session.files])
            open(os.path.join(library, "three.mp4"), "w").close()
            session.refresh_library()
            self.assertEqual(len(session.files), 3, "a new file was not picked up")
            self.assertIsNotNone(session.wizard.selected)

    def test_the_window_takes_a_source_file_not_a_directory(self):
        import os
        import tempfile
        from C.ui.web import _library_for
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "clip.mp4")
            open(source, "w").close()
            library, initial = _library_for([source])
            self.assertEqual(str(library), directory)
            self.assertEqual(str(initial), source)
            library, initial = _library_for([directory])
            self.assertEqual(str(library), directory)
            self.assertIsNone(initial)

    def test_a_paused_file_enables_resume(self):
        import os
        import tempfile
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as library:
            open(os.path.join(library, "clip.mp4"), "wb").close()
            session, ctrl = self._make(library)
            ctrl.view = lambda: {"phase": "ready", "source": None}
            session.state()
            self.assertFalse(session.state()["enabled"]["resume"])
            session.wizard.paused = SimpleNamespace(kind="file", source_id=session.wizard.selected)
            self.assertTrue(session.state()["enabled"]["resume"], "a paused file must be resumable")
            session.wizard.paused = SimpleNamespace(kind="browser", source_id=None)
            self.assertFalse(session.state()["enabled"]["resume"], "browser pause requires browser re-share")

    def test_buttons_start_disabled_when_nothing_can_run(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as library:
            open(os.path.join(library, "clip.mp4"), "wb").close()
            session, _ = self._make(library)
            enabled = session.state()["enabled"]
            for name in ("pause", "resume", "copy", "share", "stop"):
                self.assertFalse(enabled[name], name)
            # Server-side gates refuse too, even if a client bypasses disabled DOM buttons.
            self.assertFalse(session.live(False)["ok"])
            self.assertFalse(session.live(True)["ok"])
            session.set_permission(True)
            self.assertFalse(session.live(True)["ok"], "browser share refused without ready browser")

    def test_ended_transition_and_restart_clear_stale_link_and_prompt_copy(self):
        import os
        import tempfile
        import threading
        from types import SimpleNamespace
        from unittest.mock import patch

        def make_controller(phase, url):
            route = SimpleNamespace(session=SimpleNamespace(view_url=url) if url else None)
            program = SimpleNamespace(route=route, cancel=threading.Event(), phase=SimpleNamespace(value=phase))
            state = {"phase": phase}
            return SimpleNamespace(
                program=program,
                view=lambda: {"phase": state["phase"], "source": None, "published": state["phase"] == "live"},
                status=lambda: SimpleNamespace(notes=[], recovered=0),
                close=lambda: SimpleNamespace(revoked_route=True),
                _state=state,
            )

        with tempfile.TemporaryDirectory() as library, \
             patch("C.ui.web._write_clipboard", return_value=None):
            open(os.path.join(library, "clip.mp4"), "wb").close()
            ctrl1 = make_controller("live", "https://view.example.com/old-dead-token")
            ctrl2 = make_controller("live", "https://view.example.com/fresh-live-token")
            session, _ = self._make(library, ctrl1)
            session._last_phase = None
            session.tick()
            self.assertEqual(session._last_phase, "live")

            session.copy()
            self.assertEqual(session.link, "https://view.example.com/old-dead-token")
            self.assertIn("Link copied", session.state()["hint"])

            ctrl1._state["phase"] = "ended"
            session.tick()
            self.assertIsNone(session.link)

            with patch("C.ui.web.create_application", side_effect=lambda path: ctrl2):
                session._restart()
            self.assertIs(session.controller, ctrl2)
            self.assertIsNone(session.link)
            session.set_permission(True)
            hint = session.state()["hint"]
            self.assertIn("Copy room link", hint)
            self.assertNotIn("Link copied", hint)

            session.link = "https://view.example.com/leftover"
            with patch("C.ui.web.create_application", return_value=ctrl2):
                session._new()
            self.assertIsNone(session.link)


class HostGuidanceTests(unittest.TestCase):
    """Pure wording helpers: testable without Tk or a display."""

    def test_sizes(self):
        from C.ui.controller import format_size
        self.assertEqual(format_size(0), "0 B")
        self.assertEqual(format_size(512), "512 B")
        self.assertEqual(format_size(1024), "1.0 KB")
        self.assertEqual(format_size(int(1.5 * 1024 ** 3)), "1.5 GB")

    def test_next_step_covers_every_phase_and_never_leaks_a_url(self):
        from C.ui.controller import next_step
        idle_empty = next_step("idle")
        self.assertIn("Pick a file", idle_empty)
        self.assertIn("Tick the permission", next_step("idle", selected_name="movie.mp4"))
        ready = next_step("idle", selected_name="movie.mp4", permission=True)
        self.assertIn("Go live", ready)
        self.assertIn("Play", next_step("live"))
        self.assertIn("Media & Cast", next_step("live"))
        self.assertIn("Resume", next_step("ready", paused_kind="file"))
        self.assertIn("Share video", next_step("ready", paused_kind="browser"))
        self.assertIn("fullscreen", next_step("ready", ready_browser=True).lower())
        self.assertIn("fullscreen", next_step("idle", ready_browser=True).lower())
        self.assertIn("fullscreen", next_step("ready", paused_kind="browser").lower())
        self.assertIn("reconnecting", next_step("recovering").lower())
        self.assertIn("revoked", next_step("ended"))
        self.assertIn("Checking", next_step("idle", pending=True))
        self.assertIn("Stopping", next_step("idle", stopping=True))
        long_name = "x" * 90 + ".mp4"
        self.assertLess(len(next_step("idle", selected_name=long_name)), 140)
        self.assertNotIn("http", next_step("live").lower())


class WebHostBehaviorTests(unittest.TestCase):
    """HostSession behaviour, IPC contract and HTTP security without a display."""

    def _open(self, library, controller=None, directory=None):
        from unittest.mock import patch
        from C.ui import web as web_module
        ctrl = controller or _FakeController()
        patcher = patch.object(web_module, "create_application", lambda path: ctrl)
        patcher.start()
        self.addCleanup(patcher.stop)
        session = web_module.HostSession("companion.json", library, directory=directory)
        self.addCleanup(session.teardown)
        return session

    def test_permission_enables_primary_action_and_changes_guidance(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as library:
            open(os.path.join(library, "clip.mp4"), "w").close()
            session = self._open(library)
            self.assertFalse(session.state()["enabled"]["go_live"])
            self.assertIn("Tick the permission", session.state()["hint"])
            session.set_permission(True)
            self.assertTrue(session.state()["enabled"]["go_live"])
            self.assertIn("clip.mp4", session.state()["hint"])

    def test_filter_keeps_highlight_and_wizard_choice_in_lockstep(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as library:
            for name in ("Alpha Sintel.mp4", "Beta Bunny.mp4"):
                open(os.path.join(library, name), "wb").close()
            session = self._open(library)
            session.set_permission(True)
            session.set_filter("sintel")
            self.assertEqual(len(session.shown), 1)
            self.assertTrue(session.wizard.selected.endswith("Alpha Sintel.mp4"))
            session.set_filter("nothing-matches-this")
            self.assertEqual(len(session.shown), 0)
            self.assertIsNone(session.wizard.selected)
            self.assertFalse(session.permission)
            session.set_filter("")
            self.assertEqual(len(session.shown), 2)
            self.assertIsNone(session.wizard.selected)
            session.select_index(1)
            self.assertTrue(session.wizard.selected.endswith("Beta Bunny.mp4"))
            self.assertFalse(session.permission, "changing selection unticks permission")

    def test_busy_list_cannot_drift_and_reselecting_keeps_permission(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as library:
            for name in ("one.mp4", "two.mp4"):
                open(os.path.join(library, name), "wb").close()
            session = self._open(library)
            first = session.wizard.selected
            session.set_permission(True)
            session.select_index(0)
            self.assertTrue(session.permission, "reselecting same file keeps permission")
            session.pending = True
            self.assertFalse(session.state()["enabled"]["list"])
            self.assertFalse(session.select_index(1)["ok"])
            self.assertEqual(session.wizard.selected, first)
            session.pending = False
            self.assertTrue(session.state()["enabled"]["list"])

    def test_stop_resets_browser_preview_and_keeps_chosen_file(self):
        import os, tempfile, time
        from types import SimpleNamespace
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as library:
            for name in ("one.mp4", "two.mp4"):
                open(os.path.join(library, name), "wb").close()
            session = self._open(library)
            session.select_index(1)
            chosen = session.wizard.selected
            session.ready_browser = True
            session.set_permission(True)
            session.controller.close = lambda: SimpleNamespace(revoked_route=True)
            with patch.object(session.window, "cancel", return_value=None):
                session.stop()
            self.assertFalse(session.ready_browser)
            self.assertFalse(session.permission)
            deadline = time.monotonic() + 5
            while session.stop_requested.is_set() and time.monotonic() < deadline:
                session.tick()
                time.sleep(0.03)
            session.tick()
            self.assertEqual(session.wizard.selected, chosen)
            self.assertFalse(session.ready_browser)
            self.assertIn("revoked", session.message.lower())

    def test_browser_help_text_explains_fullscreen_without_wall_of_text(self):
        from pathlib import Path
        html = (Path(__file__).resolve().parents[2] / "C/ui/host.html").read_text(encoding="utf-8")
        note = html.split('class="browser-note">', 1)[1].split("</p>", 1)[0]
        self.assertIn("fullscreen", note.lower())
        self.assertIn("Share video", note)
        self.assertLess(len(note), 260, "browser helper should stay a short note, not four sentences")
        self.assertNotIn("Tools → Afterglow", html)
        self.assertNotIn("Ctrl+Q", html)

    def test_layout_ipc_is_read_only_geometry_and_never_authorizes_a_cast(self):
        import os, tempfile, shutil
        from types import SimpleNamespace
        from C.ipc import ControlServer, ControlClient, IpcError
        with tempfile.TemporaryDirectory() as library:
            open(os.path.join(library, "one.mp4"), "wb").close()
            session = self._open(library)
            rects = {name: {"x": 10, "y": 10 + 50 * i, "w": 160, "h": 40, "state": "normal"}
                     for i, name in enumerate(("list", "perm", "go_live", "share", "pause",
                                               "resume", "copy", "stop", "preview", "open"))}
            session.set_layout_rects({"width": 1100, "height": 700, "widgets": rects})
            ipc_dir = tempfile.mkdtemp(prefix="ag-web-ipc-test-")
            self.addCleanup(lambda: shutil.rmtree(ipc_dir, ignore_errors=True))
            server = ControlServer(ipc_dir, session.dispatch)
            server.start()
            self.addCleanup(server.stop)
            client = ControlClient(ipc_dir)
            snap = client.call("layout")
            self.assertEqual(snap["width"], 1100)
            for key in ("list", "perm", "go_live", "share", "pause", "resume", "copy", "stop", "preview"):
                self.assertGreater(snap["widgets"][key]["w"], 0, key)
            session.set_permission(True)
            self.assertTrue(client.call("layout")["permission"])
            session.controller.program.phase = SimpleNamespace(value="idle")
            session.controller.program.view = lambda: {"published": False}
            self.assertEqual(client.call("status")["phase"], "idle")
            for forbidden in ("start", "go_live", "share", "live", "select"):
                with self.assertRaises(IpcError):
                    client.call(forbidden)
            self.assertFalse(session.controller.program.view()["published"])

    def test_external_chromium_close_resets_ready_browser_on_tick(self):
        import os, tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as library:
            open(os.path.join(library, "one.mp4"), "wb").close()
            session = self._open(library)
            session.ready_browser = True
            with patch.object(session.window, "is_open", return_value=True):
                session.tick()
            self.assertTrue(session.ready_browser)
            with patch.object(session.window, "is_open", return_value=False):
                session.tick()
            self.assertFalse(session.ready_browser)
            self.assertFalse(session.state()["enabled"]["share"])

    def test_target_point_resolves_and_rejects_bad_rectangles(self):
        import importlib.util, sys
        tools_dir = os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), "Tools")
        sys.path.insert(0, tools_dir)
        try:
            spec = importlib.util.spec_from_file_location(
                "endurance_check", os.path.join(tools_dir, "endurance_check.py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        finally:
            sys.path.remove(tools_dir)
        snap = {"width": 1000, "height": 700,
                "widgets": {"go_live": {"x": 100, "y": 200, "w": 180, "h": 40}}}
        self.assertEqual(module.target_point(snap, "go_live"), (190, 220))
        with self.assertRaises(AssertionError):
            module.target_point(snap, "missing")
        with self.assertRaises(AssertionError):
            module.target_point({"width": 100, "height": 100,
                                 "widgets": {"go_live": {"x": 50, "y": 50, "w": 80, "h": 40}}}, "go_live")

    def test_http_security_tokens_host_origin_and_uploads(self):
        import http.client, json as jsonlib, os, tempfile, urllib.parse
        with tempfile.TemporaryDirectory() as tmp:
            library = os.path.join(tmp, "library")
            ctl_dir = os.path.join(tmp, "control")
            os.makedirs(library)
            open(os.path.join(library, "clip.mp4"), "wb").close()
            session = self._open(library, directory=ctl_dir)
            session.start_servers()
            self.assertEqual(session.httpd.server_address[0], "127.0.0.1")
            port = session.port

            def req(method, path, body=None, token="VALID", host=None, origin=None):
                headers = {}
                if host is not None:
                    headers["Host"] = host
                if token == "VALID":
                    headers["X-Afterglow-Token"] = session.token
                elif token:
                    headers["X-Afterglow-Token"] = token
                if origin is not None:
                    headers["Origin"] = origin
                payload = body
                if isinstance(body, dict):
                    payload = jsonlib.dumps(body).encode("utf-8")
                    headers["Content-Type"] = "application/json"
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(method, path, body=payload, headers=headers)
                resp = conn.getresponse()
                data = resp.read()
                hdrs = dict(resp.getheaders())
                conn.close()
                return resp.status, hdrs, data

            status, hdrs, html = req("GET", "/", token=None)
            self.assertEqual(status, 200)
            self.assertIn("script-src 'self'", hdrs.get("Content-Security-Policy", ""))
            self.assertNotIn(session.token.encode(), html)
            _, _, css = req("GET", "/styles.css", token=None)
            self.assertIn(b"DM Sans", css)
            self.assertNotIn(session.token.encode(), css)
            fav_st, fav_hdrs, fav_body = req("GET", "/favicon.ico", token=None)
            self.assertEqual(fav_st, 200)
            self.assertIn("image/x-icon", fav_hdrs.get("Content-Type", ""))
            self.assertTrue(len(fav_body) > 100)
            self.assertEqual(req("GET", "/api/state", token=None)[0], 403)
            self.assertEqual(req("GET", "/api/state", token="wrong")[0], 403)
            self.assertEqual(req("GET", "/api/state", host="evil.example")[0], 403)
            self.assertEqual(req("GET", "/", host=f"127.0.0.1:{port}")[0], 200)
            self.assertEqual(
                req("POST", "/api/select", body={"index": 0}, origin="https://evil.example")[0], 403)
            # Legit Origin and token succeed.
            self.assertEqual(
                req("POST", "/api/select", body={"index": 0}, origin=f"http://127.0.0.1:{port}")[0], 200)
            # Upload extension and traversal containment.
            self.assertEqual(
                req("POST", "/api/upload?filename=" + urllib.parse.quote("../../escape.txt"), body=b"bad")[0], 400)
            self.assertFalse(os.path.exists(os.path.join(tmp, "escape.txt")))
            st, _, body = req("POST", "/api/upload?filename=dropped.webm", body=b"webm-data")
            self.assertEqual(st, 200)
            self.assertEqual(jsonlib.loads(body)["name"], "dropped.webm")
            self.assertEqual(session.state()["selected_label"], "dropped.webm")
            # Duplicate name never overwrites the existing file.
            st, _, body2 = req("POST", "/api/upload?filename=dropped.webm", body=b"second")
            self.assertEqual(jsonlib.loads(body2)["name"], "dropped (2).webm")
            from pathlib import Path
            self.assertEqual(Path(library, "dropped.webm").read_bytes(), b"webm-data")
            # Unauthenticated upload is rejected before touching disk.
            st_noauth, hdrs_noauth, _ = req("POST", "/api/upload?filename=nope.mp4", body=b"x", token=None)
            self.assertEqual(st_noauth, 403)
            self.assertEqual(hdrs_noauth.get("Connection", "").lower(), "close")
            self.assertFalse(os.path.exists(os.path.join(library, "nope.mp4")))

            # Incomplete unauthorized body times out quickly (~0.5s) and returns 403 without hanging.
            import socket
            s = socket.create_connection(("127.0.0.1", session.port), timeout=5)
            try:
                s.sendall(
                    f"POST /api/upload?filename=partial.mp4 HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{session.port}\r\n"
                    f"Content-Length: 16\r\n\r\nx".encode("ascii")
                )
                t0 = time.monotonic()
                raw_resp = s.recv(4096)
                elapsed = time.monotonic() - t0
                self.assertIn(b"403", raw_resp)
                self.assertLess(elapsed, 3.0)
            finally:
                s.close()
            self.assertFalse(os.path.exists(os.path.join(library, "partial.mp4")))

            # Oversized unauthorized upload is rejected without draining unbounded bytes.
            s2 = socket.create_connection(("127.0.0.1", session.port), timeout=5)
            try:
                s2.sendall(
                    f"POST /api/upload?filename=huge.mp4 HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{session.port}\r\n"
                    f"Content-Length: 10000000\r\n\r\n".encode("ascii")
                )
                raw_resp2 = s2.recv(4096)
                self.assertIn(b"403", raw_resp2)
            finally:
                s2.close()
            self.assertFalse(os.path.exists(os.path.join(library, "huge.mp4")))

            # Subsequent valid authenticated request still succeeds.
            st_ok, _, _ = req("GET", "/api/state")
            self.assertEqual(st_ok, 200)

    def test_onboarding_refuses_cast_before_setup_and_stores_secrets_only_in_keyring(self):
        import json as jsonlib, os, tempfile
        from unittest.mock import patch
        from C.ui import web as web_module

        class FakeKeyring:
            store = {}
            @staticmethod
            def set_password(service, account, secret):
                FakeKeyring.store[(service, account)] = secret
            @staticmethod
            def get_password(service, account):
                return FakeKeyring.store.get((service, account))
            @staticmethod
            def delete_password(service, account):
                FakeKeyring.store.pop((service, account), None)

        with tempfile.TemporaryDirectory() as tmp:
            library = os.path.join(tmp, "lib")
            os.makedirs(library)
            cfg_path = os.path.join(tmp, "companion.json")
            session = web_module.HostSession(cfg_path, library, directory=os.path.join(tmp, "ctl"))
            self.addCleanup(session.teardown)
            self.assertTrue(session.needs_setup)
            self.assertFalse(session.live(False)["ok"], "cannot cast before relay setup")
            session.start_servers()
            import urllib.request, urllib.error
            base = f"http://127.0.0.1:{session.port}"

            def post(path, body):
                req = urllib.request.Request(
                    base + path, data=jsonlib.dumps(body).encode("utf-8"), method="POST",
                    headers={"X-Afterglow-Token": session.token, "Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        return resp.status, jsonlib.loads(resp.read())
                except urllib.error.HTTPError as e:
                    return e.code, jsonlib.loads(e.read())

            bad_affirm = {
                "mode": "remote", "view": "https://relay.test.host", "publish": "rtmps://relay.test.host/live/{session}",
                "revoke": "https://relay.test.host/revoke/{session}", "publish_secret": "pub-secret-1",
                "revoke_secret": "rev-secret-1", "affirm": {"distinct_privileges": True},
            }
            with patch.dict("sys.modules", {"keyring": FakeKeyring}):
                code, _ = post("/api/setup", bad_affirm)
            self.assertEqual(code, 400)
            self.assertFalse(os.path.exists(cfg_path))
            self.assertEqual(FakeKeyring.store, {}, "missing policy affirm must not write keyring")

            # Invalid template validation rejects ingest before touching keyring.
            for bad_pub in ("rtmp://relay.test.host/live/{session}",
                            "rtmps://relay.test.host/hls/no-session-token",
                            "rtmps://relay.test.host/hls/{session}?pass=1"):
                non_r = dict(bad_affirm, publish=bad_pub,
                             affirm={k: True for k in web_module.POLICY_KEYS})
                with patch.dict("sys.modules", {"keyring": FakeKeyring}):
                    code, _ = post("/api/setup", non_r)
                self.assertEqual(code, 400, bad_pub)
                self.assertEqual(FakeKeyring.store, {}, f"invalid template touched keyring: {bad_pub}")
            from pathlib import Path as _Path
            html_src = _Path(__file__).resolve().parents[1].joinpath("ui", "host.html").read_text(encoding="utf-8")
            self.assertIn('placeholder="rtmps://relay.invalid/hls/{session}"', html_src)

            # Valid form with mocked validation after keyring storage (production validate
            # also requires real ffmpeg/relay hosts, tested in doctor/kit checks).
            good = dict(bad_affirm, affirm={k: True for k in web_module.POLICY_KEYS})
            fake_ctrl = _FakeController()
            with patch.dict("sys.modules", {"keyring": FakeKeyring}), \
                 patch.object(web_module, "validate_config", lambda c: None), \
                 patch.object(web_module, "create_application", return_value=fake_ctrl):
                code, payload = post("/api/setup", good)
            self.assertEqual(code, 200, payload)
            self.assertTrue(payload["ok"])
            self.assertFalse(session.needs_setup)
            from pathlib import Path
            raw = Path(cfg_path).read_text(encoding="utf-8")
            self.assertNotIn("pub-secret-1", raw)
            self.assertNotIn("rev-secret-1", raw)
            self.assertEqual(FakeKeyring.store[("afterglow", "host")], "pub-secret-1")
            self.assertEqual(FakeKeyring.store[("afterglow", "host.revoke")], "rev-secret-1")


class WebBrowserConsoleTests(unittest.TestCase):
    """Real Chromium DOM against the real local HTTP server."""

    def _browser_session(self, library, tmp):
        from unittest.mock import patch
        from C.ui import web as web_module
        ctrl = _FakeController()
        patcher = patch.object(web_module, "create_application", lambda path: ctrl)
        patcher.start()
        self.addCleanup(patcher.stop)
        session = web_module.HostSession(
            os.path.join(tmp, "companion.json"), library, directory=os.path.join(tmp, "ctl"))
        session.start_servers()
        self.addCleanup(session.teardown)
        return session

    @staticmethod
    def _until(check, seconds=10, message="condition"):
        import time
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if check():
                return
            time.sleep(0.05)
        raise AssertionError("timed out waiting for " + message)

    def test_real_dom_permission_upload_dragdrop_and_nonoverlap(self):
        import tempfile, time
        from pathlib import Path
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as tmp:
            library = os.path.join(tmp, "lib")
            os.makedirs(library)
            open(os.path.join(library, "alpha.mp4"), "wb").close()
            open(os.path.join(library, "beta.webm"), "wb").close()
            session = self._browser_session(library, tmp)
            external = Path(tmp) / "picked-by-dialog.mp4"
            external.write_bytes(b"dialog-video-payload")
            errors = []
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, channel="chromium")
                try:
                    page = browser.new_page(viewport={"width": 1200, "height": 860})
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.goto(session.url_with_token(), wait_until="domcontentloaded")
                    self._until(lambda: page.locator(".lib-row").count() == 2, message="two library rows")
                    self.assertNotIn("#t=", page.url)
                    family = page.evaluate("getComputedStyle(document.body).fontFamily")
                    self.assertIn("DM Sans", family)
                    hero_font = page.evaluate("getComputedStyle(document.getElementById('hero-title')).fontFamily")
                    self.assertIn("Newsreader", hero_font)

                    self.assertTrue(page.locator("#btn-go-live").is_disabled())
                    page.click("#perm")
                    self._until(lambda: page.locator("#perm").get_attribute("aria-checked") == "true",
                                message="permission switch toggled on")
                    self.assertFalse(page.locator("#btn-go-live").is_disabled())

                    # All visible action buttons non-overlapping and inside viewport.
                    overlap = page.evaluate("""(() => {
                        const ids = ['btn-refresh','btn-add','btn-go-live','btn-open','btn-preview',
                                     'btn-share','btn-pause','btn-resume','btn-stop','perm'];
                        const rs = ids.map(id => document.getElementById(id).getBoundingClientRect());
                        const bad = [];
                        rs.forEach((a, i) => {
                            if (a.width < 20 || a.height < 20 || a.left < -1 || a.right > innerWidth + 1) bad.push(ids[i]+':bounds');
                            rs.forEach((b, j) => {
                                if (i < j && Math.min(a.right,b.right)-Math.max(a.left,b.left) > 0 &&
                                    Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top) > 0) bad.push(ids[i]+'/'+ids[j]);
                            });
                        });
                        return {bad, overflow: document.documentElement.scrollWidth > innerWidth + 1};
                    })()""")
                    self.assertEqual(overlap["bad"], [], overlap)
                    self.assertFalse(overlap["overflow"])

                    # Default app window (1180x780): primary Go live CTA stays above the fold.
                    page.set_viewport_size({"width": 1180, "height": 780})
                    page.wait_for_timeout(120)
                    go_box = page.locator("#btn-go-live").bounding_box()
                    self.assertIsNotNone(go_box)
                    self.assertLessEqual(go_box["y"] + go_box["height"], 780,
                                         "Go live button is pushed below the fold of the default window")

                    # Mobile 400px layout reflows with zero horizontal scroll.
                    page.set_viewport_size({"width": 400, "height": 900})
                    page.wait_for_timeout(150)
                    mobile_overflow = page.evaluate("document.documentElement.scrollWidth > innerWidth + 1")
                    self.assertFalse(mobile_overflow, "mobile layout overflows horizontally")
                    page.set_viewport_size({"width": 1200, "height": 860})

                    # Native file picker input uploads into the library and selects the file.
                    page.set_input_files("#file-input", str(external))
                    self._until(lambda: "picked-by-dialog.mp4" in page.locator(".lib-row .row-title").all_inner_texts(),
                                message="file picker upload appears in library")
                    self._until(lambda: "picked-by-dialog.mp4" in page.locator("#selection-label").inner_text(),
                                message="uploaded file auto-selected")

                    # Real HTML5 drop event on window adds a second dropped file.
                    page.evaluate("""(() => {
                        const dt = new DataTransfer();
                        dt.items.add(new File([new Uint8Array(128)], 'dragged.webm', {type: 'video/webm'}));
                        window.dispatchEvent(new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true}));
                    })()""")
                    self._until(lambda: "dragged.webm" in page.locator(".lib-row .row-title").all_inner_texts(),
                                message="dragged file uploaded into library")

                    # Live IPC layout reflects real DOM geometry.
                    from C.ipc import ControlClient
                    client = ControlClient(session.directory)
                    page.evaluate("window.dispatchEvent(new Event('resize'))")
                    deadline = time.monotonic() + 5
                    dom_rect = None
                    snap = {}
                    while time.monotonic() < deadline:
                        snap = client.call("layout")
                        r = page.evaluate("() => { const b = document.getElementById('btn-share').getBoundingClientRect(); return {x: b.x, y: b.y}; }")
                        got = snap["widgets"].get("share")
                        if got and abs(got["x"] - round(r["x"])) <= 3 and abs(got["y"] - round(r["y"])) <= 3:
                            break
                        page.wait_for_timeout(150)
                    got = snap["widgets"]["share"]
                    self.assertAlmostEqual(got["x"], round(r["x"]), delta=3)
                    self.assertEqual(errors, [], "browser console raised page errors")
                finally:
                    browser.close()

    def test_quit_button_closes_cleanly(self):
        import tempfile, time
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as tmp:
            library = os.path.join(tmp, "lib")
            os.makedirs(library)
            session = self._browser_session(library, tmp)
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, channel="chromium")
                try:
                    page = browser.new_page()
                    page.goto(session.url_with_token(), wait_until="domcontentloaded")
                    page.wait_for_function("document.getElementById('btn-quit') !== null")
                    page.click("#btn-quit")
                    deadline = time.monotonic() + 5
                    while not session.closing and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(session.closing, "Quit button did not close session")
                    self._until(lambda: session.shutdown_done, 5, "clean shutdown completion")
                finally:
                    browser.close()


    def test_first_click_copy_link_and_busy_stopping_hero_titles(self):
        import json as jsonlib, tempfile
        from playwright.sync_api import sync_playwright
        fake_url = "https://cast.example.net/hls/0123456789abcdef0123456789abcdef/index.m3u8"
        with tempfile.TemporaryDirectory() as tmp:
            library = os.path.join(tmp, "lib")
            os.makedirs(library)
            open(os.path.join(library, "clip.mp4"), "wb").close()
            session = self._browser_session(library, tmp)
            errors = []
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, channel="chromium")
                try:
                    ctx = browser.new_context(viewport={"width": 1180, "height": 780},
                                              permissions=["clipboard-read", "clipboard-write"])
                    page = ctx.new_page()
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    def route_copy(route):
                        route.fulfill(status=200, content_type="application/json",
                                      body=jsonlib.dumps({"ok": True, "link": fake_url}))
                    page.route("**/api/copy", route_copy)
                    hero_state = {}
                    page_url = session.url_with_token().split("#")[0]
                    api_state_url = page_url + "api/state"

                    def route_state(route):
                        import urllib.request
                        req = urllib.request.Request(api_state_url, headers={"X-Afterglow-Token": session.token})
                        with urllib.request.urlopen(req, timeout=5) as resp:
                            data = jsonlib.loads(resp.read().decode("utf-8"))
                        if hero_state:
                            data.update(hero_state)
                        else:
                            # Live cast where self.link has not been fetched into page state yet:
                            # has_link=True (route session exists) but lastState.link is null.
                            data["has_link"] = True
                            data["phase"] = "live"
                            data["link"] = None
                            data["enabled"]["copy"] = True
                        route.fulfill(status=200, content_type="application/json", body=jsonlib.dumps(data))
                    page.route("**/api/state", route_state)

                    page.goto(session.url_with_token(), wait_until="domcontentloaded")
                    self._until(lambda: page.locator(".lib-row").count() == 1, message="initial state loaded")
                    self.assertEqual(page.locator("#link-box").input_value(), "")
                    page.click("#btn-copy")
                    self._until(lambda: page.locator("#link-box").input_value() == fake_url,
                                message="link box populated from /api/copy response")
                    clip = page.evaluate("navigator.clipboard.readText()")
                    self.assertEqual(clip, fake_url, "first click must write browser clipboard from response")

                    hero_state.update({"phase": "idle", "busy": True, "stopping": False})
                    self._until(lambda: page.locator("#hero-title").inner_text() == "Starting your cast…",
                                message="busy hero title")
                    hero_state.update({"phase": "live", "busy": False, "stopping": True})
                    self._until(lambda: page.locator("#hero-title").inner_text() == "Stopping your cast…",
                                message="stopping hero title")
                    self.assertEqual(errors, [], f"page JS errors: {errors}")
                finally:
                    browser.close()


class SetupTests(unittest.TestCase):
    """Setup is a guided flow, and every policy flag starts as a real no."""

    def _run(self, answers, secrets):
        import json
        import os
        import tempfile
        from unittest.mock import patch
        from C import companion
        store = {}

        class FakeKeyring:
            @staticmethod
            def set_password(service, account, secret):
                store[(service, account)] = secret

        path = None
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "companion.json")
            prompts = iter(answers)
            with patch("builtins.input", lambda prompt="": next(prompts)), \
                 patch("getpass.getpass", side_effect=secrets), \
                 patch.dict("sys.modules", {"keyring": FakeKeyring}):
                code = companion.setup(path)
            with open(path, encoding="utf-8") as handle:
                config = json.load(handle)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        return code, config, text, store

    def test_the_happy_path_stores_both_secrets_and_persists_real_booleans(self):
        code, config, text, store = self._run(
            ["generic-rtmp", "https://live.example.invalid",
             "rtmps://ingest.example.invalid/live/{session}",
             "https://api.example.invalid/sessions/{session}",
             "afterglow", "host", "y", "y", "y", "y"],
            ["publish-secret", "revoke-secret"])
        self.assertEqual(code, 0)
        policy = config["relay"]["policy"]
        self.assertTrue(all(policy.values()), policy)
        # A secret in the config file is the failure this whole design avoids.
        self.assertNotIn("publish-secret", text)
        self.assertNotIn("revoke-secret", text)
        self.assertEqual(store[("afterglow", "host")], "publish-secret")
        self.assertEqual(store[("afterglow", "host.revoke")], "revoke-secret")

    def test_empty_input_leaves_every_flag_false_and_stores_nothing(self):
        code, config, text, store = self._run(
            ["", "https://live.example.invalid", "", "", "", "", "", "", "", ""],
            ["", ""])
        self.assertEqual(code, 0)
        policy = config["relay"]["policy"]
        self.assertEqual(policy, {"distinct_privileges": False,
                                  "encrypted_ingestion": False,
                                  "documented_adapter": False,
                                  "read_only_view": False})
        self.assertEqual(store, {})
        self.assertNotIn("hunter2", text)

    def test_a_non_https_viewing_domain_is_refused(self):
        import os
        import tempfile
        from unittest.mock import patch
        from C import companion
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "companion.json")
            with patch("builtins.input", lambda prompt="": "http://live.example.invalid"):
                self.assertEqual(companion.setup(path), 2)
            self.assertFalse(os.path.exists(path))


class ConsoleBrowserLaunchTests(unittest.TestCase):
    def test_linux_console_window_uses_password_store_basic_and_no_infobars(self):
        import sys
        from unittest.mock import patch, MagicMock
        from C.ui import web as web_module
        fake_proc = MagicMock()
        fake_proc.poll.return_value = None
        with patch.object(web_module, "_find_app_browser", return_value="/usr/bin/chromium"), \
             patch("subprocess.Popen", return_value=fake_proc) as popen, \
             patch.object(sys, "platform", "linux"):
            web_module._launch_console_window("http://127.0.0.1:9/#t=x")
        cmd = popen.call_args[0][0]
        self.assertIn("--password-store=basic", cmd)
        self.assertIn("--disable-infobars", cmd)
        self.assertTrue(any(a.startswith("--app=") for a in cmd))


class LauncherTests(unittest.TestCase):
    """One-click launchers bootstrap the venv and reach C.companion window."""

    @unittest.skipIf(sys.platform == "win32", "POSIX launcher test")
    def test_linux_launcher_creates_desktop_entry_and_starts_companion(self):
        import os, shutil, subprocess, tempfile
        from pathlib import Path
        repo = Path(__file__).resolve().parents[2]
        script_src = (repo / "Start-Afterglow-Linux.sh").read_text(encoding="utf-8")
        self.assertIn("-m C.companion window", script_src)
        self.assertIn("playwright install chromium", script_src)
        cmd_src = (repo / "Start-Afterglow-Windows.cmd").read_bytes()
        self.assertIn(b"\r\n", cmd_src, "Windows batch file must use CRLF for label jumps")
        self.assertIn(b"-m C.companion window", cmd_src)
        mac_src = (repo / "Start-Afterglow-Mac.command").read_text(encoding="utf-8")
        self.assertIn("Start-Afterglow-Linux.sh", mac_src)

        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp) / "Afterglow kit"  # space in path exercises quoting
            kit.mkdir()
            script = kit / "Start-Afterglow-Linux.sh"
            script.write_text(script_src, encoding="utf-8")
            script.chmod(0o755)
            (kit / "requirements.txt").write_text("x\n", encoding="utf-8")
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            log_file = Path(tmp) / "calls.log"
            fake_py = bin_dir / "python3"
            fake_py.write_text(
                "#!/usr/bin/env bash\n"
                "if [ \"$1\" = \"-m\" ] && [ \"$2\" = \"venv\" ]; then\n"
                "  mkdir -p \"$3/bin\"\n"
                "  printf '#!/usr/bin/env bash\\necho \"$@\" >> \"$FAKE_LOG\"\\nexit 0\\n' > \"$3/bin/python\"\n"
                "  chmod +x \"$3/bin/python\"\n"
                "  exit 0\n"
                "fi\n"
                "exit 0\n",
                encoding="utf-8")
            fake_py.chmod(0o755)
            env = dict(os.environ,
                       PATH=str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
                       FAKE_LOG=str(log_file), XDG_DATA_HOME=str(Path(tmp) / "xdg"),
                       HOME=str(Path(tmp) / "home"))
            r1 = subprocess.run(["bash", str(script), "--install"], env=env,
                                capture_output=True, text=True, timeout=20)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            desktop = Path(tmp) / "xdg/applications/afterglow-host.desktop"
            self.assertTrue(desktop.is_file(), "desktop entry was not installed")
            body = desktop.read_text(encoding="utf-8")
            self.assertIn("Name=Afterglow Host", body)
            self.assertIn("Terminal=false", body)
            self.assertIn("Start-Afterglow-Linux.sh", body)
            self.assertTrue(os.access(desktop, os.X_OK))

            log_file.unlink(missing_ok=True)
            r2 = subprocess.run(["bash", str(script)], env=env,
                                capture_output=True, text=True, timeout=20)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            calls = log_file.read_text(encoding="utf-8") if log_file.exists() else ""
            self.assertIn("-m C.companion window", calls)

    @unittest.skipIf(sys.platform == "win32", "POSIX launcher test")
    def test_linux_launcher_honors_afterglow_python_and_extensions(self):
        import os, subprocess, tempfile
        from pathlib import Path
        repo = Path(__file__).resolve().parents[2]
        script_src = (repo / "Start-Afterglow-Linux.sh").read_text(encoding="utf-8")
        cmd_src = (repo / "Start-Afterglow-Windows.cmd").read_bytes()
        self.assertIn(b"AFTERGLOW_EXTENSIONS", cmd_src)
        self.assertIn(b"extensions\\", cmd_src)
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp) / "kit"
            (kit / "extensions" / "ublock").mkdir(parents=True)
            (kit / "extensions" / "ublock" / "manifest.json").write_text('{"manifest_version":3}', encoding="utf-8")
            (kit / "extensions" / "not-an-ext").mkdir()
            script = kit / "Start-Afterglow-Linux.sh"
            script.write_text(script_src, encoding="utf-8")
            script.chmod(0o755)
            env_log = Path(tmp) / "env.log"
            override_py = Path(tmp) / "custom-python"
            override_py.write_text(
                "#!/usr/bin/env bash\n"
                "printf 'AFTERGLOW_EXTENSIONS=%s ARGS=%s\\n' \"$AFTERGLOW_EXTENSIONS\" \"$*\" >> \"$ENV_LOG\"\n"
                "exit 0\n",
                encoding="utf-8")
            override_py.chmod(0o755)
            env = dict(os.environ, AFTERGLOW_PYTHON=str(override_py), ENV_LOG=str(env_log),
                       HOME=str(Path(tmp) / "home"), XDG_DATA_HOME=str(Path(tmp) / "xdg"))
            env.pop("AFTERGLOW_EXTENSIONS", None)
            r = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            text = env_log.read_text(encoding="utf-8")
            self.assertIn("AFTERGLOW_EXTENSIONS=" + str((kit / "extensions" / "ublock").resolve()), text)
            self.assertNotIn("not-an-ext", text)
            self.assertIn("ARGS=-m C.companion window", text)
            self.assertFalse((kit / ".venv").exists(), "AFTERGLOW_PYTHON must skip .venv creation")


class ControlDirectoryTests(unittest.TestCase):
    """The control channel must be findable by something outside the process."""

    def test_the_override_is_honoured(self):
        import os
        from C.ipc import default_directory
        saved = os.environ.get("AFTERGLOW_CONTROL_DIR")
        try:
            os.environ["AFTERGLOW_CONTROL_DIR"] = "/tmp/ag-control-test"
            self.assertEqual(default_directory(), "/tmp/ag-control-test")
        finally:
            if saved is None:
                os.environ.pop("AFTERGLOW_CONTROL_DIR", None)
            else:
                os.environ["AFTERGLOW_CONTROL_DIR"] = saved

    def test_the_default_is_absolute_and_private(self):
        import os
        from C.ipc import default_directory
        saved = os.environ.get("AFTERGLOW_CONTROL_DIR")
        try:
            os.environ.pop("AFTERGLOW_CONTROL_DIR", None)
            path = default_directory()
            self.assertTrue(os.path.isabs(path), path)
            self.assertIn("afterglow", path.lower())
        finally:
            if saved is not None:
                os.environ["AFTERGLOW_CONTROL_DIR"] = saved

    def test_a_second_window_is_refused(self):
        """One window, one cast. The lock is what enforces it."""
        import tempfile
        from C.lifecycle import Lifecycle, LifecycleError
        with tempfile.TemporaryDirectory() as directory:
            first = Lifecycle(directory)
            first.acquire()
            try:
                with self.assertRaises(LifecycleError):
                    Lifecycle(directory).acquire()
            finally:
                first.release()


class WebEntryPointTests(unittest.TestCase):
    """Guards against names dropped from C.ui.web during refactors."""

    def test_module_names_resolve(self):
        from C.ui import web
        for name in ("shutil", "default_directory", "Lifecycle", "LifecycleError"):
            self.assertTrue(hasattr(web, name), name)
        web._find_app_browser()  # must not raise NameError

    def test_main_runs_session_and_releases_lock(self):
        import tempfile
        from unittest import mock
        from C.ui import web
        with tempfile.TemporaryDirectory() as tmp:
            lib = os.path.join(tmp, "lib")
            ctl = os.path.join(tmp, "ctl")
            with mock.patch.object(web, "default_directory", lambda: ctl), \
                    mock.patch.object(web, "HostSession") as hs:
                hs.return_value.run.return_value = 0
                self.assertEqual(web.main([lib]), 0)
                hs.return_value.teardown.assert_called_once()
                self.assertEqual(web.main([lib]), 0)  # lock was released

    def test_main_reports_running_instance(self):
        import tempfile
        from unittest import mock
        from C.ui import web
        with tempfile.TemporaryDirectory() as tmp:
            ctl = os.path.join(tmp, "ctl")
            with mock.patch.object(web, "default_directory", lambda: ctl), \
                    mock.patch.object(web, "HostSession") as hs:
                hs.return_value.run.side_effect = lambda: web.main([tmp]) 
                self.assertEqual(web.main([tmp]), 1)


class WebpageCaptureHardeningTests(unittest.TestCase):
    """Covers webpage URL admission, fail-closed frame inspection and multi-video tabCapture refusal."""

    def test_open_url_rejects_invalid_and_private_without_gating_live_cast(self):
        import tempfile
        from unittest.mock import MagicMock, patch
        from C.ui import web as web_module
        with tempfile.TemporaryDirectory() as tmp:
            lib = os.path.join(tmp, "lib")
            os.makedirs(lib)
            ctrl = _FakeController()
            ctrl.phase = "live"
            ctrl.gate = MagicMock()
            with patch.object(web_module, "create_application", lambda path: ctrl):
                s = web_module.HostSession("companion.json", lib, directory=os.path.join(tmp, "ctl"))
                self.addCleanup(s.teardown)
                s.ready_browser = True
                for bad in ("http://example.org/watch", "https://127.0.0.1/admin", "https://router.local/"):
                    res = s.open_url(bad)
                    self.assertFalse(res["ok"], bad)
                    self.assertTrue(res.get("error"), bad)
                ctrl.gate.assert_not_called()
                self.assertTrue(s.ready_browser)

                s.pending = True
                busy = s.open_url("https://example.org/watch")
                self.assertFalse(busy["ok"])
                self.assertIn("working", busy["error"].lower())
                s.pending = False

                s.closing = True
                closing = s.open_url("https://example.org/watch")
                self.assertFalse(closing["ok"])
                self.assertIn("closing", closing["error"].lower())
                s.closing = False

    def test_inspect_frames_records_uninspectable_http_frames_only(self):
        from C.browser_capture import _inspect_frames

        class _El:
            def __init__(self, box):
                self._box = box

            def bounding_box(self):
                return self._box

        class _Frame:
            def __init__(self, url, detached=False, result=None, boom=False, box=None):
                self.url = url
                self._detached = detached
                self._result = result
                self._boom = boom
                self._box = box

            def is_detached(self):
                return self._detached

            def frame_element(self):
                return _El(self._box)

            def evaluate(self, _js):
                if self._boom:
                    raise RuntimeError("cross-origin frame blocked")
                return self._result

        class _Page:
            def __init__(self, frames):
                self.frames = frames

        p = _Page([
            _Frame("https://player.example.org/embed", result={"fullscreen": True, "eligible": 1, "playing": 1, "drm": False}),
            _Frame("about:blank", boom=True),
            _Frame("https://detached.example.org/", detached=True, boom=True),
            _Frame("https://tracker.example.net/pixel", boom=True, box={"width": 1, "height": 1}),
            _Frame("https://hidden.example.net/ad", boom=True, box=None),
            _Frame("https://opaque.example.net/frame", boom=True, box={"width": 640, "height": 360}),
        ])
        info = _inspect_frames(p)
        self.assertTrue(info["fullscreen"])
        self.assertEqual(info["eligible"], 1)
        self.assertEqual(info["playing"], 1)
        self.assertEqual(info["uninspectable"], 1)

    def test_tab_fallback_refuses_multiple_videos_and_uninspectable_frames(self):
        import threading
        from unittest.mock import patch
        from C.browser import ElementCapture, PrivateWindow

        class _FakeCdp:
            def send(self, method, params=None):
                if method == "Page.getFrameTree":
                    return {"frameTree": {"frame": {"id": "f1"}}}
                if method == "Page.createIsolatedWorld":
                    return {"executionContextId": 1}
                if method == "Runtime.evaluate":
                    return {"result": {"value": {"ok": False, "reason": "no_visible_video"}}}
                return {}

            def detach(self):
                pass

        class _FakeCtx:
            def new_cdp_session(self, _page):
                return _FakeCdp()

        class _FakeBrowser:
            _generation = 1
            _context = _FakeCtx()
            _page = object()
            _popup_kills_capture = True

        pw = PrivateWindow()
        pw.browser = _FakeBrowser()
        self.addCleanup(pw.pool.shutdown, False)

        for probe, expected_reason in (
            ({"fullscreen": True, "eligible": 2, "playing": 2, "drm": False, "uninspectable": 0}, "multiple_videos"),
            ({"fullscreen": True, "eligible": 1, "playing": 1, "drm": False, "uninspectable": 1}, "frame_uninspectable"),
            ({"fullscreen": True, "eligible": 1, "playing": 0, "drm": False, "uninspectable": 0}, "not_playing"),
        ):
            guard = ElementCapture()
            ready = threading.Event()
            with patch("C.browser._inspect_frames", return_value=probe):
                pw._record(guard, ready)
            self.assertEqual(guard.reason, expected_reason, probe)

    def test_source_mode_gating_empty_url_open_local_and_drop_reason(self):
        import tempfile
        from unittest.mock import patch
        from C.browser import ElementCapture
        from C.ui import web as web_module
        with tempfile.TemporaryDirectory() as tmp:
            lib = os.path.join(tmp, "lib")
            os.makedirs(lib)
            ctrl = _FakeController()
            with patch.object(web_module, "create_application", lambda path: ctrl):
                s = web_module.HostSession("companion.json", lib, directory=os.path.join(tmp, "ctl"))
                self.addCleanup(s.teardown)
                # Empty library: no active source -> permission cannot be enabled.
                st = s.set_permission(True)
                self.assertFalse(st["permission"])
                self.assertFalse(st["source_ready"])
                self.assertFalse(st["enabled"]["perm"])
                # Empty URL refused without mutating state.
                s.ready_browser = True
                empty_res = s.open_url("   ")
                self.assertFalse(empty_res["ok"])
                self.assertTrue(s.ready_browser)
                # Busy/closing open_local refused without mutating permission/ready_browser.
                f1 = os.path.join(lib, "clip.mp4")
                open(f1, "wb").close()
                s.refresh_library()
                s.select_path(f1)
                self.assertEqual(s.source_mode, "file")
                s.set_permission(True)
                self.assertTrue(s.permission)
                s.pending = True
                self.assertFalse(s.open_local()["ok"])
                self.assertTrue(s.permission)
                s.pending = False
                # Mismatched live(browser=True) rejected in file mode.
                self.assertFalse(s.live(browser=True)["ok"])
                # Mid-stream capture drop reason surfaces in HostService.message.
                g = ElementCapture()
                g.reason = "track_lost"
                s.window.active = g
                s._last_phase = "live"
                ctrl.view = lambda: {"phase": "ready", "source": None}
                s.tick()
                self.assertIn("track stopped", s.message.lower())

    def test_preflight_codec_check_and_lifecycle_teardown_once(self):
        import tempfile
        from unittest.mock import patch
        from C.lifecycle import Lifecycle
        from C.preflight import check_ffmpeg_codecs, run_preflight

        ff = check_ffmpeg_codecs()
        self.assertTrue(ff["ok"], ff)
        report = run_preflight(check_chromium=False)
        self.assertIn("ffmpeg", report["checks"])
        self.assertTrue(report["checks"]["ffmpeg"]["ok"])

        with patch("C.preflight._list_ffmpeg_names", side_effect=[
            (True, {"aac"}, ""),
            (True, {"vp8", "opus"}, ""),
        ]):
            bad = check_ffmpeg_codecs("/fake/ffmpeg")
            self.assertFalse(bad["ok"])
            self.assertIn("encoder:libx264", bad["missing"])

        with tempfile.TemporaryDirectory() as tmp:
            lc = Lifecycle(tmp)
            calls = []
            self.assertTrue(lc._run_teardown_once(calls.append, "CTRL_LOGOFF_EVENT"))
            self.assertFalse(lc._run_teardown_once(calls.append, "CTRL_SHUTDOWN_EVENT"))
            self.assertEqual(calls, ["CTRL_LOGOFF_EVENT"])
            self.assertTrue(lc.ending)

    def test_bundled_ffmpeg_resolver_lifecycle_wiring_and_state_fixes(self):
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch
        from C.encoders.continuous import ContinuousConfig, Decoder
        from C.encoders.ffmpeg import EncoderConfig, FFmpegEncoder
        from C.program import MediaSource
        from C.preflight import _check_chromium
        from C.ui import web as web_module

        # Issue 1: Decoder and FFmpegEncoder resolve AFTERGLOW_FFMPEG when binary == "ffmpeg".
        with tempfile.TemporaryDirectory() as tmp:
            fake_ff = os.path.join(tmp, "ffmpeg.exe")
            open(fake_ff, "wb").close()
            fake_vid = os.path.join(tmp, "a.mp4")
            open(fake_vid, "wb").close()
            with patch.dict(os.environ, {"AFTERGLOW_FFMPEG": fake_ff}):
                cmd = FFmpegEncoder(EncoderConfig()).command(None)
                self.assertEqual(cmd[0], fake_ff)
                with patch("C.encoders.continuous.subprocess.Popen") as popen, \
                        patch("C.encoders.continuous.threading.Thread"):
                    popen.return_value = MagicMock(stdout=None)
                    Decoder(MediaSource(fake_vid, "file", True, "a"), ContinuousConfig())
                    self.assertEqual(popen.call_args[0][0][0], fake_ff)

            # Issue 2: HostSession.run(lock=...) wires lock.install(shutdown_and_wait) and restores.
            lib = os.path.join(tmp, "lib")
            os.makedirs(lib)
            ctrl = _FakeController()
            with patch.object(web_module, "create_application", lambda path: ctrl):
                s = web_module.HostSession("companion.json", lib, directory=os.path.join(tmp, "ctl"))
                self.addCleanup(s.teardown)
                fake_lock = MagicMock()
                s.shutdown_done = True
                with patch.object(s, "start_servers"), patch.object(s, "teardown"):
                    self.assertEqual(s.run(auto_open=False, lock=fake_lock), 0)
                fake_lock.install.assert_called_once_with(s.shutdown_and_wait)
                fake_lock.restore.assert_called_once()

                # Issue 5: live(browser=True) preserves browser state across phase == "ended" restart.
                s.shutdown_done = False
                s.source_mode = "browser"
                s.ready_browser = True
                s.permission = True
                ctrl.view = lambda: {"phase": "ended", "source": None}
                with patch.object(s, "submit", return_value=True) as sub:
                    res = s.live(browser=True)
                self.assertTrue(res["ok"])
                self.assertEqual(s.source_mode, "browser")
                self.assertTrue(s.ready_browser)
                self.assertEqual(s.browser_state, "starting")
                sub.assert_called_once()

                # Issue 6: live state exposes link while keeping link_copied False until copy().
                ctrl.view = lambda: {"phase": "live", "source": "clip.mp4", "published": True}
                ctrl.program.route.session = SimpleNamespace(view_url="https://relay.invalid/hls/abc/index.m3u8")
                s.link = None
                s.link_copied = False
                st = s.state()
                self.assertTrue(st["has_link"])
                self.assertEqual(st["link"], "https://relay.invalid/hls/abc/index.m3u8")
                self.assertFalse(st["link_copied"])
                self.assertIn("Copy room link", st["hint"])
                self.assertNotIn("Link copied", st["hint"])

        # Issue 8: _check_chromium checks real binary presence.
        ch = _check_chromium()
        self.assertIn("ok", ch)
        self.assertIn("detail", ch)


if __name__ == "__main__":
    unittest.main()