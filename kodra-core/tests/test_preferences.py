import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server.preferences import sanitize_preferences, DEFAULT_PREFERENCES
from server.public_api import public_record

class PreferencesTest(unittest.TestCase):
    def test_defaults_and_validation(self):
        p = sanitize_preferences({"theme":"light","language":"xx","evil":1,
            "custom_instructions":"x"*5000,"notifications":{"build":False,"x":True}})
        self.assertEqual(p["theme"],"light"); self.assertEqual(p["language"],"en")
        self.assertNotIn("evil",p); self.assertEqual(len(p["custom_instructions"]),2000)
        self.assertFalse(p["notifications"]["build"])
    def test_quota_display_clamped_to_plan(self):
        r = public_record({"plan":"free","monthly_quota":100,
            "monthly_token_cap":999999,"rate_limit_per_minute":99})
        self.assertEqual((r["monthly_quota"],r["monthly_token_cap"],r["rate_limit_per_minute"]),(50,100000,5))
    def test_persist_on_user_record(self):
        from server.accounts import AccountStore
        from server.storage import JsonStorage
        with tempfile.TemporaryDirectory() as d:
            store = AccountStore(backend=JsonStorage(users_path=os.path.join(d,"u.json"),
                keys_path=os.path.join(d,"k.json")))
            out = store.signup("a@example.com","password123")
            user = store.authenticate(out["token"])
            prefs = store.update_preferences(user, {"theme":"light","accent":"violet"})
            self.assertEqual(prefs["theme"],"light")
            again = store.authenticate(out["token"])
            self.assertEqual(store.get_preferences(again)["accent"],"violet")
            self.assertEqual(store.public_user(again)["preferences"]["theme"],"light")
if __name__=="__main__": unittest.main()
