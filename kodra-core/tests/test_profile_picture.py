import base64, io, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image
from server.profile_picture import (ProfilePictureError, decode_upload,
                                    detect_format, optimize_avatar)
from server.public_api import PublicApiError


def img_bytes(fmt="PNG", size=(800, 600), color=(10, 120, 200), exif=False):
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    if exif and fmt == "JPEG":
        ex = Image.Exif(); ex[271] = "SecretCamera"
        img.save(out, format=fmt, exif=ex)
    else:
        img.save(out, format=fmt)
    return out.getvalue()


class ProfilePictureTest(unittest.TestCase):
    def test_valid_formats_optimized_512_metadata_stripped(self):
        for fmt in ("PNG", "JPEG", "WEBP"):
            jpeg, meta = optimize_avatar(img_bytes(fmt, exif=True))
            self.assertEqual(detect_format(jpeg), "jpeg")
            with Image.open(io.BytesIO(jpeg)) as out:
                self.assertEqual(out.size, (512, 512))
                self.assertFalse(dict(out.getexif()))  # metadata gone
            self.assertEqual(meta["width"], 512)

    def test_invalid_and_corrupted_rejected(self):
        for bad in (b"not an image", b"\x89PNG\r\n\x1a\n" + b"junk" * 50,
                    img_bytes("GIF"), b""):
            with self.assertRaises(ProfilePictureError):
                optimize_avatar(bad)
        with self.assertRaises(ProfilePictureError):  # too small
            optimize_avatar(img_bytes(size=(16, 16)))

    def test_oversize_rejected_before_decode(self):
        big = base64.b64encode(b"\xff\xd8\xff" + b"x" * (11 * 1024 * 1024)).decode()
        with self.assertRaises(ProfilePictureError) as ctx:
            decode_upload({"image_base64": big})
        self.assertEqual(ctx.exception.status, 413)

    def test_persistence_isolation_remove(self):
        from server.accounts import AccountStore
        from server.storage import JsonStorage
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "u.json")
            store = AccountStore(backend=JsonStorage(
                users_path=path, keys_path=os.path.join(d, "k.json")))
            a = store.signup("a@example.com", "password123")
            b = store.signup("b@example.com", "password123")
            user_a = store.authenticate(a["token"])
            user_b = store.authenticate(b["token"])
            payload = {"image_base64": "data:image/png;base64," +
                       base64.b64encode(img_bytes()).decode()}
            out = store.set_profile_picture(user_a, payload)
            self.assertTrue(out["has_avatar"])
            # public payload: presence only, never the bytes
            pub = store.public_user(store.authenticate(a["token"]))
            self.assertTrue(pub["has_avatar"]); self.assertNotIn("avatar_data", pub)
            # isolation: B has no picture and cannot read A's (no id param)
            self.assertFalse(store.get_profile_picture(user_b)["has_avatar"])
            self.assertTrue(store.get_profile_picture(user_a)["image_data_uri"]
                            .startswith("data:image/jpeg;base64,"))
            # survives a fresh store over the same DB (restart/redeploy)
            store2 = AccountStore(backend=JsonStorage(
                users_path=path, keys_path=os.path.join(d, "k.json")))
            again = store2.authenticate(a["token"])
            self.assertTrue(store2.get_profile_picture(again)["has_avatar"])
            # invalid upload preserves the existing picture
            with self.assertRaises(PublicApiError):
                store.set_profile_picture(user_a, {"image_base64": "aGVsbG8="})
            self.assertTrue(store.get_profile_picture(user_a)["has_avatar"])
            # remove -> initials fallback state
            store.remove_profile_picture(user_a)
            self.assertFalse(store.get_profile_picture(user_a)["has_avatar"])
            self.assertFalse(store.public_user(
                store.authenticate(a["token"]))["has_avatar"])


if __name__ == "__main__":
    unittest.main()
