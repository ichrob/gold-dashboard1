import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
import zipfile

import archive_rotation as rotation
import drive_archive_encryption as sealing
import evidence_archive as archive


class RotationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        key = 'test-only-rotation-fixture-' * 2
        settings = patch.dict(os.environ, {'BOB_ARCHIVE_WORK_DIRECTORY':tmp.name,
                    'BOB_ARCHIVE_RECOVERY_ROOT_TOKEN':key, 'PUSH_SERVICE_TOKEN':key})
        settings.start()
        self.addCleanup(settings.stop)

    def snapshot(self, day, values, column='data'):
        path = self.root / f'{day}.zip'
        payload = b''.join(sorted((f'{v}\n'.encode() for v in values)))
        part = dict(file='0.copy', name='evidence', columns=[[column,'text']], segment=0,
                    rows=len(values), bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        manifest = dict(version=archive.VERSION, scope=rotation.SCOPE, tables=[part],
                        createdAt=f'2026-11-{day}T01:00:00+00:00', sourceSchema='public',
                        sourceDatabase='fixture',postgresVersion=160002)
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr('0.copy', payload)
            bundle.writestr('manifest.json', json.dumps(manifest))
        return path

    def test_100_to_102_and_changed_history(self):
        old = self.snapshot(20, range(100))
        self.assertTrue(rotation.covered(old, self.snapshot(21, range(102))))
        self.assertFalse(rotation.covered(old, self.snapshot(21, range(1,103))))
        self.assertFalse(rotation.covered(old, self.snapshot(21, range(102), 'other')))
        self.assertFalse(rotation.covered(self.snapshot(20, ['a','a']), self.snapshot(21, ['a','b','c'])))
        self.assertFalse(rotation.covered(self.snapshot(22, [1]), self.snapshot(21, [1,2])))

    def test_originals_retained_even_after_durable_proof(self):
        drive = MagicMock(folder_id='fixture-folder')
        objects = {}
        def seal(day, values):
            path = self.snapshot(day,values)
            digest = archive.digest(path)
            ciphertext = path.with_suffix('.sealed')
            sealing.seal(path,ciphertext,digest)
            key = f'file-fixture-{day}'
            objects[key] = ciphertext.read_bytes()
            return dict(version=archive.VERSION,scope=rotation.SCOPE,driveFolderId='fixture-folder',
                driveFileId=key,receiptFileId=f'receipt-fixture-{day}',archiveSha256=digest,
                restoreTargetPolicy='aiven-uri-validated', restoreIsolation='separate-database-instance',
                encryptionVersion=sealing.FORMAT,remoteDownloadVerified=True,restoreVerified=True,
                encryptionVerified=True,recoveryKeyVerified=True,evidenceDeleted=False,deletionPermitted=False)
        records = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(102)]
        old, new = seal(20,records[:100]), seal(21,records)
        from httplib2 import Response
        from googleapiclient.errors import HttpError
        from archive_rotation_restore import recover
        names = {}
        missing = HttpError(Response({'status':404}),b'{}')
        def upload(path, checksum, *, reserved_id):
            self.assertEqual(archive.digest(path), checksum)
            objects[reserved_id] = path.read_bytes()
            names[reserved_id] = path.name
            return reserved_id
        drive.upload.side_effect = upload
        def download(key, destination, max_bytes):
            self.assertEqual(len(objects[key]),max_bytes)
            destination.write_bytes(objects[key])
        drive.download.side_effect = download
        etag = ['"fixture-etag"']
        def identity(drive, proof):
            if proof['driveFileId'] not in objects:
                raise missing
            data = objects[proof['driveFileId']]
            return hashlib.sha256(data).hexdigest(),len(data),'1',etag[0]
        api = drive.api.files.return_value
        api.delete.return_value.headers = {}
        api.generateIds.return_value.execute.return_value = {'ids':['fixture-recipe']}
        def metadata(drive, key):
            if key not in objects:
                raise missing
            digest = hashlib.sha256(objects[key]).hexdigest()
            return dict(sha256Checksum=digest, id=key, name=names[key],parents=[drive.folder_id],
                        size=len(objects[key]), shared=False,trashed=False,appProperties={'bobArchiveSha256':digest})
        drive.api.revisions.return_value.list.return_value.execute.return_value = {'revisions':[{'id':'1'}]}
        api.list.return_value.execute.side_effect = lambda: {'files':[{'id':k,'name':v} for k,v in names.items()]}
        persist = MagicMock()
        with patch.object(rotation,'_identity',side_effect=identity), \
                patch('archive_upload_recovery._metadata',side_effect=metadata), \
                patch('archive_rotation_restore._metadata',side_effect=metadata):
            self.assertEqual(rotation.retire(drive,old,new,persist),'deletion-disabled-by-policy')
            drive.upload.assert_not_called()
            drive.download.assert_not_called()
            persist.assert_not_called()
            self.assertEqual(rotation.retire(drive, old, {**new,'restoreVerified':False}, persist,
                                             prepare_only=True),'proof-incomplete')
            api.delete.assert_not_called()
            with self.assertRaises(OSError):
                rotation.retire(drive,old,new,MagicMock(side_effect=OSError),prepare_only=True)
            api.delete.assert_not_called()
            etag[0] = None
            self.assertEqual(rotation.retire(drive,old,new,persist),'deletion-disabled-by-policy')
            drive.upload.assert_not_called()
            api.delete.assert_not_called()
            self.assertEqual(rotation.retire(drive,old,new,persist,prepare_only=True),
                             'replacement-prepared-original-retained')
            api.delete.assert_not_called()
            self.assertIn(old['driveFileId'],objects)
            prior = {}
            for call in persist.call_args_list:
                prior.update(call.args[0])
            self.assertTrue(prior['coverageVerified'])
            self.assertEqual(prior['recipeDriveFileId'],'fixture-recipe')
            self.assertEqual(drive.upload.call_count,1)
            self.assertEqual(rotation.retire(drive,old,new,persist,prior),
                             'deletion-disabled-by-policy')
            api.delete.assert_not_called()
            etag[0] = '"fixture-etag"'
            self.assertEqual(rotation.retire(drive,old,new,persist,prior,prepare_only=True),
                             'replacement-prepared-original-retained')
            api.delete.assert_not_called()
            self.assertEqual(drive.upload.call_count,1)
            self.assertEqual(rotation.retire(drive,old,new,persist,prior),'deletion-disabled-by-policy')
            self.assertEqual(drive.upload.call_count,1)
            self.assertIn(old['driveFileId'],objects)
            self.assertIn(new['driveFileId'],objects)
            api.delete.assert_not_called()
            # A real replacement-only readback must not even query the old object.
            # Keep the old object present throughout this proof.
            drive.download.reset_mock()
            with patch.object(rotation, '_identity', wraps=identity) as observed_identity:
                independent = self.root/'replacement-only.zip'
                recover(drive,old['driveFileId'],old['archiveSha256'],independent,
                        replacement_only=True)
                self.assertEqual(archive.digest(independent),old['archiveSha256'])
                self.assertNotIn(old['driveFileId'],
                    [call.args[1]['driveFileId'] for call in observed_identity.call_args_list])
                self.assertNotIn(old['driveFileId'],
                    [call.args[0] for call in drive.download.call_args_list])
            self.assertIn(old['driveFileId'],objects)
            with patch('archive_rotation_restore._recipe_for',
                       side_effect=ValueError('No independent recipe')):
                with self.assertRaises(ValueError):
                    recover(drive,old['driveFileId'],old['archiveSha256'],
                            self.root/'must-not-fallback.zip',replacement_only=True)
            self.assertFalse((self.root/'must-not-fallback.zip').exists())
            # A malicious/incorrect list result must not alias the excluded original.
            drive.download.reset_mock()
            with patch.object(api.list.return_value.execute, 'side_effect',
                              lambda: {'files':[{'id':old['driveFileId'],'name':'alias'}]}), \
                    patch('archive_rotation_restore._metadata') as metadata_lookup:
                with self.assertRaises(ValueError):
                    recover(drive,old['driveFileId'],old['archiveSha256'],
                            self.root/'aliased-recipe.zip',replacement_only=True)
                metadata_lookup.assert_not_called()
                drive.download.assert_not_called()
            api.delete.assert_not_called()
            # Simulate a separate historical missing-object scenario in this
            # in-memory fixture only, to prove the recovery reader still works.
            del objects[old['driveFileId']]
            # MagicMock side_effect takes precedence over return_value. Clear the
            # alias-probe callback explicitly before the independent history case.
            api.list.return_value.execute.side_effect = None
            api.list.return_value.execute.return_value = {'files':[{'id':'fixture-recipe','name':names['fixture-recipe']}]}
            output = self.root/'recovered.zip'
            recover(drive,old['driveFileId'],old['archiveSha256'],output)
            self.assertEqual(archive.digest(output),old['archiveSha256'])
        self.assertEqual(persist.call_count,3)
        api.delete.assert_not_called()

    def test_recovery_rejects_repeated_object_id_with_different_digest(self):
        from archive_rotation_restore import recover
        from httplib2 import Response
        from googleapiclient.errors import HttpError
        old_id, base_id = 'fixture-old-id', 'fixture-base-id'
        missing = HttpError(Response({'status':404}), b'{}')
        for target in (old_id, base_id):
            with self.subTest(repeated_id=target):
                drive = MagicMock()
                destination = self.root / ('cycle-' + target + '.zip')
                with patch('archive_rotation_restore._recipe_for', side_effect=[
                        (self.root/'first.gz', 'b'*64, base_id),
                        (self.root/'second.gz', 'c'*64, target)]) as recipe, \
                        patch.object(rotation, '_identity', side_effect=missing) as identity, \
                        patch.object(rotation, '_download') as download:
                    with self.assertRaisesRegex(ValueError, 'Invalid recovery chain'):
                        recover(drive, old_id, 'a'*64, destination, replacement_only=True)
                    self.assertEqual(recipe.call_count, 2)
                    identity.assert_called_once_with(
                        drive, {'driveFileId':base_id, 'archiveSha256':'b'*64})
                    download.assert_not_called()
                    drive.download.assert_not_called()
                    self.assertFalse(destination.exists())

    def test_unique_old_value_reconstructed_with_compact_residual(self):
        from archive_rotation_recipe import verified_recipe,restore
        old = self.snapshot(20,['a','a','b','d'])
        new = self.snapshot(21,['a','b','b','c','d'])
        recipe = verified_recipe(old,archive.digest(old),new,archive.digest(new),self.root)
        self.assertEqual(len(recipe['residuals']['evidence']),1)
        output = self.root/'restored.zip'
        restore(recipe,new,output)
        self.assertEqual(output.read_bytes(),old.read_bytes())
