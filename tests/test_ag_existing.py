import threading
import unittest
from unittest.mock import patch
from uuid import uuid4
from relay import desktop_queue as q
from relay.domain import Invalid
from pathlib import Path
import tempfile


class ExistingConversation(unittest.TestCase):
    def test_queue_reuses_exact_target_and_never_creates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            cid, busy, wrong = (str(uuid4()) for _ in range(3))
            def summary(id, project, status):
                return dict(trajectoryId=str(uuid4()), workspaceRoot=None, status="CASCADE_RUN_STATUS_"+status,
                            trajectoryType="CORTEX_TRAJECTORY_TYPE_CASCADE", summary="Fixture",
                            workspaces=[dict(workspaceFolderAbsoluteUri=project.as_uri())])
            methods=[]
            def call(self, method, payload):
                methods.append((method, payload))
                if method=="GetAllCascadeTrajectories":
                    return dict(trajectorySummaries={cid:summary(cid,root,"IDLE"),
                         busy:summary(busy,root,"RUNNING"),wrong:summary(wrong,root/"other","IDLE")})
                if method=="GetUserStatus":
                    return {}
                if method=="SendUserCascadeMessage":
                    return {}
                raise AssertionError(method)
            with patch.object(q._DesktopBackground,"__init__",return_value=None), \
                 patch.object(q._DesktopBackground,"call",call), \
                 patch.object(q.antigravity_catalog,"choices_from_status",return_value=[
                     dict(model=q.EXACT_PREFIX+"fixture",nativeEnum="MODEL_FIXTURE")]):
                for blocked in (busy,wrong,str(uuid4())):
                    with self.assertRaises(Invalid):
                        q._dispatch_background(root,"fixture","1"*32,"2"*48,root/"lease",
                                               threading.Event(),threading.Event(),blocked)
                    self.assertFalse((root/"lease").exists())
                self.assertEqual(q._dispatch_background(root,"fixture","1"*32,"2"*48,root/"lease",
                                                       threading.Event(),threading.Event(),cid),cid)
                self.assertEqual([p["cascadeId"] for m,p in methods if m=="SendUserCascadeMessage"],[cid])
                self.assertNotIn("StartCascade",q._DesktopBackground._METHODS)
