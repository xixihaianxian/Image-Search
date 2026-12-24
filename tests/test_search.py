import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

import numpy as np
import torch
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from crud import retrieve
from database.init_db import initialize_database
from model.retrieve import Folders, ImageFeatures, Images
from main import app
from routers import retrieve as retrieve_router
from utils import database_contrl, inference_models


class SearchBoundaryTest(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.addCleanup(app.dependency_overrides.pop, database_contrl.get_db)
        app.dependency_overrides[database_contrl.get_db] = lambda: None
        self.client = stack.enter_context(TestClient(app))
        self.payload = {
            "imagePath": "gallery.jpg", "targetImage": "query.jpg", "method": "vgg16", "top": 0,
        }
        self.fields = {"image_path": "gallery.jpg", "method": "vgg16", "search_model": "swift"}

    def test_top_zero_skips_feature_generation_and_search_in_both_modes(self):
        with patch.object(retrieve, "slow_search_images", new_callable=AsyncMock) as slow, \
             patch.object(retrieve, "swift_search_images", new_callable=AsyncMock) as swift, \
             patch.object(retrieve_router, "generate_features", new_callable=AsyncMock) as generate:
            for mode in ("slow", "swift"):
                with self.subTest(mode=mode):
                    responses = (
                        self.client.post(f"/retrieve/{mode}/search/images", json=self.payload),
                        self.client.post("/retrieve/anchor/box/image",
                                         data={**self.fields, "search_model": mode, "top": "0"},
                                         files={"anchor": ("query.png", b"test", "image/png")}),
                    )
                    for response in responses:
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.json()["data"], [])
        slow.assert_not_awaited()
        swift.assert_not_awaited()
        generate.assert_not_awaited()

    def test_top_is_forwarded_for_path_and_uploaded_queries(self):
        with patch.object(retrieve, "fetch_models", new_callable=AsyncMock, return_value=["vgg16"]), \
             patch.object(retrieve_router, "generate_features", new_callable=AsyncMock):
            for mode in ("slow", "swift"):
                with self.subTest(mode=mode), \
                     patch.object(retrieve, f"{mode}_search_images", new_callable=AsyncMock, return_value=[]) as search:
                    regular = self.client.post(f"/retrieve/{mode}/search/images", json={**self.payload, "top": 3})
                    uploaded = self.client.post("/retrieve/anchor/box/image",
                                                data={**self.fields, "search_model": mode, "top": "2"},
                                                files={"anchor": ("query.png", b"test", "image/png")})
                    self.assertEqual(regular.status_code, 200)
                    self.assertEqual(uploaded.status_code, 200)
                    self.assertEqual([call.kwargs["top"] for call in search.await_args_list], [3, 2])

    def test_invalid_top_is_a_validation_error_for_json_and_upload(self):
        for top in (-1, 201):
            with self.subTest(top=top):
                response = self.client.post("/retrieve/swift/search/images", json={**self.payload, "top": top})
                self.assertEqual(response.status_code, 422)
                response = self.client.post("/retrieve/anchor/box/image", data={**self.fields, "top": str(top)},
                                            files={"anchor": ("query.png", b"test", "image/png")})
                self.assertEqual(response.status_code, 422)

    def test_empty_gallery_page(self):
        with patch.object(retrieve, "fetch_images", new_callable=AsyncMock, return_value=None):
            response = self.client.get("/retrieve/display/gallery", params={"folder": "empty", "page": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["message"], "No more pictures!")


class FeatureSearchTest(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.vector_dir = Path(stack.enter_context(TemporaryDirectory())) / "vectors"
        stack.enter_context(patch.object(retrieve.inquiry, "load_config", return_value={"vector_dir": str(self.vector_dir)}))
        stack.enter_context(patch.object(retrieve, "image_path_to_folder_id", new_callable=AsyncMock, return_value=1))
        self.args = {"target_image": "query.jpg", "image_path": "gallery.jpg", "config_file": "test.yml", "method": "vgg16"}

    def test_missing_vectors_skip_query_inference(self):
        db = Mock(execute=AsyncMock(return_value=Mock(all=Mock(return_value=[]))))
        with patch.object(retrieve, "feature_by_image_path_form_vgg16", new_callable=AsyncMock) as infer:
            self.assertEqual(asyncio.run(retrieve.swift_search_images(**self.args, db=db, top=10)), [])
            self.assertEqual(asyncio.run(retrieve.slow_search_images(**self.args, db=db, top=10)), [])
        infer.assert_not_awaited()

    def test_swift_caps_top_at_vector_count_and_preserves_result_shape(self):
        path = self.vector_dir / "vgg16" / "1" / "gallery.jpg.npy"
        path.parent.mkdir(parents=True)
        vector = np.array([1, 0], dtype=np.float32)
        np.save(path, vector)
        folder = self.vector_dir / "gallery"
        image = Mock(path=str(folder / "gallery.jpg"), thumbnail_path="/upload/sample.jpg", extension=".jpg")
        image.name = "gallery.jpg"
        result_set = Mock(all=Mock(return_value=[(image, "vgg16/1/gallery.jpg.npy")]))
        db = Mock(execute=AsyncMock(return_value=result_set))
        with patch.object(retrieve, "feature_by_image_path_form_vgg16", new_callable=AsyncMock, return_value=vector):
            result = asyncio.run(retrieve.swift_search_images(**self.args, db=db, top=200))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["image"], image.path)
        self.assertEqual(result[0]["name"], "gallery.jpg")
        self.assertAlmostEqual(result[0]["similarity"], 1)

    def test_both_modes_return_only_the_highest_ranked_matches(self):
        self.vector_dir.mkdir()
        rows = []
        for name, values in (("low", [0, 1]), ("best", [1, 0]), ("middle", [0.6, 0.8])):
            filename = f"{name}.npy"
            np.save(self.vector_dir / filename, np.array(values, dtype=np.float32))
            image = Mock(path=f"{name}.jpg", thumbnail_path=f"/upload/{name}.jpg", extension=".jpg")
            image.name = name
            rows.append((image, filename))
        db = Mock(execute=AsyncMock(return_value=Mock(all=Mock(return_value=rows))))
        query = np.array([1, 0], dtype=np.float32)
        with patch.object(retrieve, "feature_by_image_path_form_vgg16", new_callable=AsyncMock, return_value=query):
            for search in (retrieve.slow_search_images, retrieve.swift_search_images):
                for top, expected in ((0, []), (1, ["best"]), (2, ["best", "middle"]), (20, ["best", "middle", "low"])):
                    with self.subTest(search=search.__name__, top=top):
                        result = asyncio.run(search(**self.args, db=db, top=top))
                        self.assertEqual([item["name"] for item in result], expected)

    def test_up_to_date_openclip_gallery_does_not_load_model(self):
        image = self.vector_dir / "photos" / "gallery.jpg"
        path = self.vector_dir / "openclip" / "1" / "gallery.jpg.npy"
        path.parent.mkdir(parents=True)
        path.touch()
        row = Mock(path=str(image)), "openclip/1/gallery.jpg.npy"
        db = Mock(execute=AsyncMock(return_value=Mock(all=Mock(return_value=[row]))))
        with patch.object(inference_models, "get_openclip_model") as load:
            asyncio.run(retrieve.openclip_image_feature_vector(str(image), "test.yml", db))
        load.assert_not_called()


class RelativeFeatureTest(TestCase):
    def test_search_uses_the_feature_column_without_rebuilding_the_path(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / "gallery.db"
            initialize_database(database)
            asyncio.run(self.check_relocated_gallery(root, database))

    async def check_relocated_gallery(self, root, database):
        engine = create_async_engine(URL.create("sqlite+aiosqlite", database=str(database)))
        try:
            async with async_sessionmaker(engine)() as db:
                folder = root / "photos"
                image_path = str(folder / "nested" / "photo.jpg")
                vector_root = root / "vector"
                vector = vector_root / "custom" / "stored.npy"
                vector.parent.mkdir(parents=True)
                feature = np.array([1, 0], dtype=np.float32)
                np.save(vector, feature)
                np.save(vector.parent / "orphan.npy", feature)
                db.add(Folders(id=1, folder_path=str(folder), name="photos", indicate="one"))
                db.add(Images(folder_id=1, path=image_path, name="photo.jpg", extension=".jpg",
                              thumbnail_path="/upload/photo.jpg"))
                await db.commit()

                args = dict(target_image=image_path, image_path=image_path, db=db,
                            config_file="test.yml", method="vgg16")
                with patch.object(retrieve.inquiry, "load_config", return_value={"vector_dir": str(vector_root)}), \
                     patch.object(retrieve, "feature_by_image_path_form_vgg16", new_callable=AsyncMock, return_value=feature) as infer:
                    self.assertEqual(await retrieve.slow_search_images(**args, top=10), [])
                    infer.assert_not_awaited()

                    await retrieve.insert_dat_(
                        [ImageFeatures(model="vgg16", path=image_path, feature=str(vector))], db, vector_root,
                    )
                    self.assertEqual((await db.scalars(select(ImageFeatures.feature))).all(), ["custom/stored.npy"])
                    for result in (await retrieve.slow_search_images(**args, top=10),
                                   await retrieve.swift_search_images(**args, top=10)):
                        self.assertEqual(len(result), 1)
                        self.assertEqual(result[0]["image"], image_path)
                        self.assertEqual(result[0]["feature"], str(vector))
                        self.assertEqual(result[0]["thumbnail"], "/upload/photo.jpg")
                    self.assertEqual(await retrieve.images_needing_features(1, "vgg16", vector_root, db), [])
                    vector.unlink()
                    self.assertEqual(await retrieve.images_needing_features(1, "vgg16", vector_root, db), [image_path])
        finally:
            await engine.dispose()


    def test_existing_reference_does_not_depend_on_the_vector_directory(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            vector = root / "stored.npy"
            np.save(vector, np.array([1, 0], dtype=np.float32))
            image = Mock(path="photo.jpg", thumbnail_path="/upload/photo.jpg", extension=".jpg")
            image.name = "photo.jpg"
            rows = Mock(all=Mock(return_value=[(image, str(vector))]))
            db = Mock(execute=AsyncMock(return_value=rows))
            with patch.object(retrieve, "image_path_to_folder_id", new_callable=AsyncMock, return_value=1):
                entries = asyncio.run(retrieve.gallery_search_entries(
                    image.path, db, {"vector_dir": str(root / "unused")}, "vgg16",
                ))
            self.assertEqual([entry["feature"] for entry in entries], [str(vector)])

    def test_both_generators_store_paths_relative_to_the_configured_vector_root(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / "gallery.db"
            initialize_database(database)
            asyncio.run(self.check_generated_paths(root, database))

    async def check_generated_paths(self, root, database):
        engine = create_async_engine(URL.create("sqlite+aiosqlite", database=str(database)))
        try:
            async with async_sessionmaker(engine)() as db:
                folder = root / "photos"
                image_path = str(folder / "nested" / "photo.jpg")
                db.add(Folders(id=1, folder_path=str(folder), name="photos", indicate="one"))
                db.add(Images(folder_id=1, path=image_path, name="photo.jpg", extension=".jpg",
                              thumbnail_path="/upload/photo.jpg"))
                await db.commit()

                vector_root = root / "custom vectors"
                config = {"vector_dir": str(vector_root)}
                device = torch.device("cpu")
                tensor = torch.tensor([[1.0, 0.0]])
                clip = Mock()
                clip.encode_image.return_value = tensor
                with patch.object(retrieve.inquiry, "load_config", return_value=config), \
                     patch.object(inference_models, "get_vgg16_model", return_value=(device, torch.nn.Identity())), \
                     patch.object(inference_models, "get_openclip_model", return_value=(device, clip, None)), \
                     patch.object(retrieve.data, "DataLoader", side_effect=[
                         [([image_path], tensor)], [(tensor, [image_path])],
                     ]):
                    await retrieve.vgg16_image_feature_vector(image_path, "test.yml", db)
                    await retrieve.openclip_image_feature_vector(image_path, "test.yml", db)

                paths = (await db.scalars(select(ImageFeatures.feature).order_by(ImageFeatures.model))).all()
                self.assertEqual(paths, ["openclip/1/nested/photo.jpg.npy", "vgg16/1/nested/photo.jpg.npy"])
                for path in paths:
                    self.assertTrue((vector_root / path).is_file())
        finally:
            await engine.dispose()


class ModelCacheTest(TestCase):
    def test_concurrent_first_use_only_loads_once(self):
        slot = inference_models._ModelSlot()
        key = (None, torch.device("cpu"))
        load = Mock(return_value=object())
        ready = Barrier(2, timeout=5)

        def get_model():
            ready.wait()
            return slot.get(key, load)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda _: get_model(), range(2)))
        self.assertIs(first, second)
        load.assert_called_once_with()

    def test_failed_load_is_retryable(self):
        slot = inference_models._ModelSlot()
        key = (None, torch.device("cpu"))
        model = object()
        load = Mock(side_effect=[RuntimeError("cannot load"), model])
        with self.assertRaises(RuntimeError):
            slot.get(key, load)
        self.assertIs(slot.get(key, load), model)
        self.assertIs(slot.get(key, load), model)
        self.assertEqual(load.call_count, 2)

    def test_vgg16_reuses_the_inference_module(self):
        with patch.object(inference_models, "_vgg16", inference_models._ModelSlot()), \
             patch.object(inference_models.vgg16_feature_extraction, "Vgg16FeatureExtractor") as extractor, \
             patch.object(inference_models.data_collection, "FeatureStripping", return_value=torch.nn.Identity()):
            extractor.return_value.device = torch.device("cpu")
            extractor.return_value.weight_path = "vgg16.pth"
            _, module = inference_models.get_vgg16_model("test.yml")
            self.assertIs(inference_models.get_vgg16_model("test.yml")[1], module)
            self.assertFalse(module.training)
            extractor.return_value.load_vgg16.assert_called_once_with()

    def test_openclip_caches_model_and_preprocessing_by_path(self):
        preprocess = Mock()
        with patch.object(inference_models, "_openclip", inference_models._ModelSlot()), \
             patch.object(inference_models.openclip_feature_extraction.ClipModel, "load_clip_model",
                          side_effect=lambda: (torch.nn.Identity(), preprocess)) as load:
            config = {"device": "cpu", "open_clip_weight": "first.safetensors"}
            _, model, transform = inference_models.get_openclip_model(config)
            self.assertIs(inference_models.get_openclip_model(config)[1], model)
            self.assertIs(transform, preprocess)
            self.assertFalse(model.training)
            load.assert_called_once_with()
            _, other, _ = inference_models.get_openclip_model({**config, "open_clip_weight": "second.safetensors"})
            self.assertIsNot(other, model)
            self.assertEqual(load.call_count, 2)
