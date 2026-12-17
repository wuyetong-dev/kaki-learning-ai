"""课文和临时答复须按实际合成参数共同标识音频与词界。"""
import asyncio
import hashlib
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from edu import tts


class TeacherVoiceTest(TestCase):
    def test_local_track_replaces_unplayed_failure_and_does_not_overwrite_standard(self):
        clip = tts.Clip("test", require_range=True)
        marks = [{"text": "我们", "startMs": 75, "endMs": 425}]
        with patch.object(tts, "_synth", side_effect=OSError()), \
                patch.object(tts, "_public_path") as cache, \
                patch("edu.local_speech.synthesize", return_value=(bytes(6000), marks)), \
                patch.object(tts, "_save_public") as save:
            cache.return_value.is_file.return_value = False
            asyncio.run(tts._produce(clip, tts.WELCOME, "male"))
        meta = clip.metadata(False)
        self.assertTrue(meta["localVoice"])
        self.assertEqual(meta["audioMs"], 1000)
        self.assertEqual(meta["speechMarks"], marks)
        save.assert_not_called()

    def test_never_concatenate_a_second_voice_on_interrupted_stream(self):
        clip = tts.Clip("test", bytearray(1600))
        with patch.object(tts, "_synth", side_effect=OSError()), patch("edu.local_speech.synthesize") as offline:
            asyncio.run(tts._produce(clip, "已经开始的朗读", "male"))
        offline.assert_not_called()
        self.assertFalse(clip.metadata(False)["audioUrl"])

    def test_existing_female_recording_and_retuned_male_keys(self):
        line = tts.SEGMENTS[0]["narration"]
        previous_female = hashlib.sha1(f"zh-CN-XiaoxiaoNeural|-8%|{line}".encode()).hexdigest()[:16]
        previous_male = hashlib.sha1(f"zh-CN-YunxiNeural|-8%|{line}".encode()).hexdigest()[:16]
        self.assertEqual(tts._key(line, "female"), previous_female)
        self.assertNotEqual(tts._key(line, "male"), previous_male)
        for text in (line, "想一想，绿字写出了什么？"):
            original = tts._key(text, "male")
            for changes in ({"pitch": "-2Hz"}, {"rate": "-5%"}):
                retuned = replace(tts.VOICES["male"], **changes)
                with patch.dict(tts.VOICES, male=retuned):
                    self.assertNotEqual(tts._key(text, "male"), original)

    def test_speech_and_marks_use_the_same_preset(self):
        for voice in ("male", "female"):
            clip = tts.Clip(tts._key(tts.WELCOME, voice))
            with patch("edge_tts.Communicate") as synth:
                synth.return_value.stream.return_value.__aiter__.return_value = [
                    {"type": "WordBoundary", "text": "初次", "offset": 500000, "duration": 3500000},
                    {"type": "audio", "data": b"sample"},
                ]
                asyncio.run(tts._synth(clip, tts.WELCOME, voice))
            preset = tts.VOICES[voice]
            self.assertEqual(synth.call_args.args, (tts.WELCOME, preset.name))
            self.assertEqual(synth.call_args.kwargs["pitch"], preset.pitch)
            self.assertEqual(synth.call_args.kwargs["rate"], preset.rate)
            self.assertEqual(synth.call_args.kwargs["boundary"], "WordBoundary")
            self.assertEqual(clip.marks, [{"text": "初次", "startMs": 50, "endMs": 400}])
            self.assertEqual(clip.data, b"sample")
