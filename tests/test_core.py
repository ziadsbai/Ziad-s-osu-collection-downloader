import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import core
from collector_browser import CollectorBridge, TOOLBAR_SCRIPT, collection_id_from_url


SAMPLE = {
    "id": 1867,
    "name": "Aim Control Collection",
    "description": "A sample collection",
    "uploader": {"username": "Mapper"},
    "beatmapCount": 3,
    "favourites": 12,
    "unknownChecksums": [],
    "beatmapsets": [
        {"id": 12345, "beatmaps": [
            {"id": 101, "checksum": "0123456789abcdef0123456789abcdef"},
            {"id": 102, "checksum": "1123456789abcdef0123456789abcdef"},
        ]},
        {"id": 67890, "beatmaps": [
            {"id": 103, "checksum": "2123456789abcdef0123456789abcdef"},
        ]},
    ],
}


BEATMAPS_PAGE = {
    "hasMore": False,
    "nextPageCursor": None,
    "beatmaps": [
        {
            "id": 101,
            "beatmapset_id": 12345,
            "checksum": "0123456789abcdef0123456789abcdef",
            "version": "Another",
            "difficulty_rating": 5.24,
            "bpm": 180,
            "total_length": 142,
            "mode": "osu",
            "mods": ["HD"],
            "beatmapset": {
                "artist": "Camellia",
                "title": "Exit This Earth's Atomosphere",
                "creator": "Camellia",
            },
        },
        {
            "id": 102,
            "beatmapset_id": 12345,
            "checksum": "1123456789abcdef0123456789abcdef",
            "version": "Galaxy Collapse",
            "beatmapset": {
                "artist": "Camellia",
                "title": "Exit This Earth's Atomosphere",
                "creator": "Camellia",
            },
        },
        {
            "id": 103,
            "beatmapset_id": 67890,
            "checksum": "2123456789abcdef0123456789abcdef",
            "version": "Hard",
            "beatmapset": {
                "artist": "xi",
                "title": "Blue Zenith",
                "creator": "xi",
            },
        },
    ],
}


class CoreTests(unittest.TestCase):
    def test_browser_accepts_only_osucollector_collection_urls(self):
        self.assertEqual(
            collection_id_from_url("https://osucollector.com/collections/1867/aim-control"),
            1867,
        )
        self.assertEqual(collection_id_from_url("https://www.osucollector.com/collections/42"), 42)
        self.assertIsNone(collection_id_from_url("https://example.com/collections/42"))
        self.assertIsNone(collection_id_from_url("https://osucollector.com/users/42"))
        self.assertIsNone(collection_id_from_url("javascript:alert(1)"))

    def test_bridge_download_collection_validates_and_queues_download_action(self):
        class FakeResponse:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        bridge = CollectorBridge(8765, "test-token")
        with patch("collector_browser.urlopen", return_value=FakeResponse()) as mocked:
            result = bridge.download_collection("https://osucollector.com/collections/1867/aim-control")
        self.assertTrue(result["ok"])
        request = mocked.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data)["type"], "download")
        self.assertEqual(json.loads(request.data)["url"], "https://osucollector.com/collections/1867/aim-control")

    def test_bridge_refuses_non_collection_urls_without_network_access(self):
        bridge = CollectorBridge(8765, "test-token")
        with patch("collector_browser.urlopen") as mocked:
            result = bridge.download_collection("https://example.com/collections/1867")
        self.assertFalse(result["ok"])
        mocked.assert_not_called()

    def test_browser_toolbar_offers_direct_download_action(self):
        self.assertIn("Download collection", TOOLBAR_SCRIPT)
        self.assertIn("download_collection(location.href)", TOOLBAR_SCRIPT)
        self.assertIn("App accepted it", TOOLBAR_SCRIPT)

    def test_browser_toolbar_javascript_uses_real_template_literal(self):
        self.assertIn("style.textContent = `", TOOLBAR_SCRIPT)
        self.assertIn("${barId}", TOOLBAR_SCRIPT)
        self.assertNotIn("\\`", TOOLBAR_SCRIPT)
        self.assertNotIn("\\${barId}", TOOLBAR_SCRIPT)

    def test_extract_numeric_or_url_id(self):
        self.assertEqual(core.extract_collection_id("1867"), 1867)
        self.assertEqual(core.extract_collection_id("https://osucollector.com/collections/1867/aim-control"), 1867)

    def test_fetch_collection_parses_checksums(self):
        with patch.object(core, "_request_json", return_value=SAMPLE):
            collection = core.fetch_collection("1867")
        self.assertEqual(collection.collection_id, 1867)
        self.assertEqual(collection.name, "Aim Control Collection")
        self.assertEqual(collection.set_count, 2)
        self.assertEqual(len(collection.checksums), 3)

    def test_fetch_collection_adds_map_names_from_beatmaps_v2(self):
        def fake_request(url, timeout=25):
            return BEATMAPS_PAGE if "beatmapsV2" in url else SAMPLE

        with patch.object(core, "_request_json", side_effect=fake_request):
            collection = core.fetch_collection("1867")

        first = collection.beatmapsets[0]
        self.assertEqual(first.artist, "Camellia")
        self.assertEqual(first.title, "Exit This Earth's Atomosphere")
        self.assertEqual(first.creator, "Camellia")
        self.assertEqual(first.display_name, "Camellia — Exit This Earth's Atomosphere")
        self.assertEqual(collection.set_count, 2)

    def test_difficulty_parser_accepts_camel_case_and_bad_lengths(self):
        difficulty = core._difficulty_from_payload({
            "id": 991,
            "version": "Expert",
            "starRating": 6.12,
            "bpm": 190,
            "totalLength": "Infinity",
            "modeName": "osu",
            "requiredMods": [{"acronym": "DT"}],
        })
        self.assertIsNotNone(difficulty)
        self.assertEqual(difficulty.stars, 6.12)
        self.assertIsNone(difficulty.length_seconds)
        self.assertEqual(difficulty.mods, ("DT",))
        self.assertEqual(difficulty.mode, "osu")

    def test_fetch_collection_parses_optional_difficulty_metadata(self):
        def fake_request(url, timeout=25):
            return BEATMAPS_PAGE if "beatmapsV2" in url else SAMPLE

        with patch.object(core, "_request_json", side_effect=fake_request):
            collection = core.fetch_collection("1867")

        first = collection.beatmapsets[0]
        self.assertEqual(len(first.difficulties), 2)
        self.assertEqual(first.difficulties[0].version, "Another")
        self.assertEqual(first.difficulties[0].stars, 5.24)
        self.assertEqual(first.difficulties[0].bpm, 180)
        self.assertEqual(first.difficulties[0].length_seconds, 142)
        self.assertEqual(first.difficulties[0].mode, "osu")
        self.assertEqual(first.difficulties[0].mods, ("HD",))
        self.assertIsNone(first.difficulties[1].stars)

    def test_download_progress_contains_map_name_and_set_id(self):
        def fake_request(url, timeout=25):
            return BEATMAPS_PAGE if "beatmapsV2" in url else SAMPLE

        with patch.object(core, "_request_json", side_effect=fake_request):
            collection = core.fetch_collection("1867")

        def fake_download(beatmapset, folder, include_video, overwrite, cancel_event):
            return beatmapset.set_id, "downloaded", "test mirror"

        events = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            core, "_download_set", side_effect=fake_download
        ):
            core.download_collection(collection, tmp, threads=2, progress=events.append)

        progress_events = [event for event in events if event.get("type") == "progress"]
        self.assertEqual(len(progress_events), 2)
        self.assertTrue(all("map_name" in event and "set_id" in event for event in progress_events))
        self.assertIn(
            ("Camellia — Exit This Earth's Atomosphere", 12345),
            [(event["map_name"], event["set_id"]) for event in progress_events],
        )

    def test_beatmapset_filename_includes_artist_title_and_set_id(self):
        beatmapset = core.BeatmapSet(
            set_id=12345,
            checksums=(),
            beatmap_ids=(),
            artist="Camellia",
            title="Exit This Earth's Atomosphere",
        )
        self.assertEqual(
            core.beatmapset_filename(beatmapset),
            "Camellia - Exit This Earth's Atomosphere [12345].osz",
        )

    def test_beatmapset_filename_removes_windows_invalid_characters(self):
        beatmapset = core.BeatmapSet(
            set_id=42, checksums=(), beatmap_ids=(),
            artist='A/B:C*D?', title='Song "Title"',
        )
        filename = core.beatmapset_filename(beatmapset)
        self.assertTrue(filename.endswith(" [42].osz"))
        self.assertFalse(any(char in filename for char in '<>:"/\\|?*'))

    def test_legacy_id_only_archive_is_renamed_without_redownloading(self):
        beatmapset = core.BeatmapSet(
            set_id=12345, checksums=(), beatmap_ids=(),
            artist="Camellia", title="Exit This Earth's Atomosphere",
        )
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            legacy = folder / "12345.osz"
            with core.zipfile.ZipFile(legacy, "w") as archive:
                archive.writestr("difficulty.osu", "osu file")
            result = core._download_set(
                beatmapset, folder, True, False, core.threading.Event()
            )
            named = folder / core.beatmapset_filename(beatmapset)
            self.assertEqual(result[1], "skipped")
            self.assertIn(named.name, result[2])
            self.assertTrue(named.exists())
            self.assertFalse(legacy.exists())

    def test_collection_db_has_header_and_checksum_strings(self):
        payload = core.build_collection_db("My Maps", [
            "0123456789abcdef0123456789abcdef",
            "1123456789abcdef0123456789abcdef",
        ])
        self.assertEqual(int.from_bytes(payload[:4], "little", signed=True), 20191106)
        self.assertEqual(int.from_bytes(payload[4:8], "little", signed=True), 1)
        self.assertIn(b"My Maps", payload)
        self.assertIn(b"0123456789abcdef0123456789abcdef", payload)

    def test_write_collection_db_is_created(self):
        with patch.object(core, "_request_json", return_value=SAMPLE):
            collection = core.fetch_collection("1867")
        with tempfile.TemporaryDirectory() as tmp:
            path = core.write_collection_db(Path(tmp), collection)
            self.assertTrue(path.exists())
            self.assertGreater(path.stat().st_size, 20)

    def test_download_run_writes_db_and_reports_counts(self):
        with patch.object(core, "_request_json", return_value=SAMPLE):
            collection = core.fetch_collection("1867")
        def fake_download(beatmapset, folder, include_video, overwrite, cancel_event):
            return beatmapset.set_id, "downloaded", "test mirror"
        events = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(core, "_download_set", side_effect=fake_download):
            result = core.download_collection(collection, tmp, threads=2, progress=events.append)
            self.assertTrue((Path(tmp) / "collection.db").exists())
        self.assertEqual(result["downloaded"], 2)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["total"], 2)
        self.assertTrue(any(event.get("type") == "done" for event in events))

    def test_mirror_urls_use_documented_routes(self):
        urls = dict(core._mirror_urls(12345, include_video=True))
        self.assertEqual(urls["osu!direct"], "https://osu.direct/api/d/12345")
        self.assertEqual(urls["Nerinyan"], "https://api.nerinyan.moe/d/12345")
        self.assertEqual(urls["catboy.best"], "https://catboy.best/d/12345")
        self.assertEqual(urls["Beatconnect"], "https://beatconnect.io/b/12345")
        self.assertEqual(urls["Sayobot"], "https://txy1.sayobot.cn/beatmaps/download/full/12345")
        self.assertEqual(urls["Hinamizawa"], "https://mirror.hinamizawa.ai/api/v1/hinai/d/12345")

    def test_no_video_uses_supported_mirror_options(self):
        urls = dict(core._mirror_urls(12345, include_video=False))
        self.assertEqual(urls["Sayobot"], "https://txy1.sayobot.cn/beatmaps/download/novideo/12345")
        self.assertEqual(urls["Hinamizawa"], "https://mirror.hinamizawa.ai/api/v1/hinai/d/12345?noVideo=1")

    def test_invalid_checksum_is_not_written(self):
        with self.assertRaises(core.CollectError):
            core.build_collection_db("Empty", ["not-a-checksum"])


if __name__ == "__main__":
    unittest.main()
