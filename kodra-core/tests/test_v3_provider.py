import json, os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from agent.providers import KodraV3Provider, ProviderError, build_provider, v3_status, clear_provider_cooldowns
TASK=[{"role":"user","content":"fix"}]
class R:
 def __init__(s,t): s.raw=json.dumps({"choices":[{"message":{"content":t},"finish_reason":"stop"}]}).encode()
 def read(s): return s.raw
 def __enter__(s): return s
 def __exit__(s,*a): return False
class T(unittest.TestCase):
 def setUp(self): clear_provider_cooldowns()
 def test_default_off(self):
  with mock.patch.dict(os.environ,{"GEMINI_API_KEY":"g"},clear=True):
   self.assertEqual(build_provider("gemini").name,"gemini"); self.assertFalse(v3_status()["enabled"])
 def test_mock_endpoint_json(self):
  cap={}
  def fake(req,timeout=None): cap['url']=req.full_url; cap['h']=dict(req.headers); cap['b']=json.loads(req.data); return R('{"tool":"read_file","args":{"relative_path":"a.py"}}')
  with mock.patch.dict(os.environ,{"KODRA_V3_ENDPOINT":"https://v3.example/v1/chat/completions","KODRA_V3_API_KEY":"secret-x","KODRA_V3_MODEL":"kodra-v3"},clear=True):
   p=KodraV3Provider()
   with mock.patch("agent.providers.urllib.request.urlopen",fake): out=p.complete("planner",TASK)
  self.assertIn("read_file",out); self.assertEqual(cap['h'].get("Authorization"),"Bearer secret-x"); self.assertEqual(cap['b']['model'],"kodra-v3")
 def test_non_json_falls_back(self):
  def fake(req,timeout=None):
   if "v3.example" in req.full_url: return R("hello prose")
   return R('{"final":"gemini fallback"}')
  env={"KODRA_V3_ENABLED":"true","KODRA_V3_ENDPOINT":"https://v3.example/v1/chat/completions","OPENROUTER_API_KEY":"or"}
  with mock.patch.dict(os.environ,env,clear=True):
   p=build_provider("gemini"); self.assertEqual(p.chain[0],"kodra_v3")
   with mock.patch("agent.providers.urllib.request.urlopen",fake): out=p.complete("planner",TASK)
  self.assertIn("gemini fallback",out)
 def test_status_no_secrets(self):
  with mock.patch.dict(os.environ,{"KODRA_V3_ENABLED":"1","KODRA_V3_ENDPOINT":"https://x","KODRA_V3_API_KEY":"secret-x"},clear=True):
   st=v3_status(); self.assertTrue(st["enabled"] and st["api_key_configured"]); self.assertNotIn("secret-x",str(st))
if __name__=="__main__": unittest.main()
