import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from database.init_db import initialize_database
from utils.gallery_paths import GalleryPaths


class GalleryPathsTest(unittest.TestCase):
    def test_windows_path_round_trip(self):
        with TemporaryDirectory() as tmp:
            mapping = GalleryPaths('E:/Shared Photos', tmp)
            image = Path(tmp).resolve() / 'Folder' / 'test image.png'
            self.assertEqual(mapping.to_server(r'e:\shared photos\Folder\test image.png'), image)
            self.assertEqual(mapping.to_host(str(image)), r'E:\Shared Photos\Folder\test image.png')
            self.assertEqual(mapping.to_server('E:/Shared Photos'), Path(tmp).resolve())

    def test_posix_path_round_trip(self):
        with TemporaryDirectory() as tmp:
            mapping = GalleryPaths('/home/example/Photos', tmp)
            file = '/home/example/Photos/album/one.png'
            self.assertEqual(mapping.to_host(str(mapping.to_server(file))), file)

    def test_rejects_paths_outside_mount(self):
        with TemporaryDirectory() as tmp:
            mapping = GalleryPaths('E:/Photos', tmp)
            for path in ('E:/Photos-bak/test.png', 'E:/Photos/../test.png', 'D:/Photos/test.png'):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    mapping.to_server(path)


class DatabaseStartupTest(unittest.TestCase):
    def test_initializing_again_keeps_existing_rows(self):
        with TemporaryDirectory() as tmp:
            database = Path(tmp) / 'image_search.db'
            initialize_database(database)
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute(
                    'INSERT INTO folders (folder_path, name, indicate) VALUES (?, ?, ?)',
                    ('/app/gallery', 'gallery', 'test'),
                )
            initialize_database(database)
            with closing(sqlite3.connect(database)) as connection:
                models = connection.execute('SELECT model FROM models ORDER BY id').fetchall()
                folders = connection.execute('SELECT folder_path FROM folders').fetchall()
            self.assertEqual(models, [('vgg16',), ('openclip',)])
            self.assertEqual(folders, [('/app/gallery',)])


if __name__ == '__main__':
    unittest.main()
