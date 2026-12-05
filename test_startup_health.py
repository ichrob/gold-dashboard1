import unittest
from unittest.mock import patch, Mock
import server
class StartupHealthTests(unittest.TestCase):
 def test_startup_not_reported_ready(self):
  with patch.object(server.auto_collection,'health',return_value={'enabled':True,'running':True,'cfdFeed':{'state':'starting'}}), patch.dict(server.FIB_MONITOR_HEALTH,configured=True,status='starting',lastSuccessAt=None):
   result=server.service_health()
   self.assertFalse(result['ready']);self.assertEqual(result['status'],'degraded')
   self.assertIn('market-feed-not-current',result['reasons']);self.assertIn('background-not-current',result['reasons'])
 def test_recovered_same_runtime_identity(self):
  with patch.object(server.auto_collection,'health',return_value={'enabled':True,'running':True,'cfdFeed':{'state':'current'}}), patch.dict(server.FIB_MONITOR_HEALTH,configured=True,status='active',lastSuccessAt=int(server.time.time())):
   a=server.service_health();b=server.service_health()
   self.assertTrue(a['ready']);self.assertEqual(a['runtime']['processId'],b['runtime']['processId'])
 def test_dead_worker_restarts_once(self):
  worker=Mock();worker.is_alive.return_value=True
  with patch.dict(server.FIB_MONITOR_HEALTH,configured=True),patch.object(server,'_FIB_THREAD',None),patch.object(server.threading,'Thread',return_value=worker) as ctor:
   server.ensure_fibonacci_monitor();server.ensure_fibonacci_monitor()
   ctor.assert_called_once();worker.start.assert_called_once()
 def test_research_restart_respects_owner_pause(self):
  for flag, expected in (('1', False), ('0', True)):
   with (self.subTest(flag=flag),
       patch.dict(server.os.environ, BOB_SIMULATION_PAUSED=flag),
       patch.object(server, 'PUSH_SERVICE_URL', 'configured'),
       patch.object(server, 'PUSH_SERVICE_TOKEN', 'configured'),
       patch.object(server.strategy_lab_background, 'status', return_value={'running':False}),
       patch.object(server.candle_reliability, 'start'),
       patch.object(server.snaptrade_bridge, 'start'),
       patch('auxiliary_workers.maintain'),
       patch.object(server.auto_collection, 'health', return_value={}),
       patch.object(server.bob_self_healing, 'restart_worker') as restart,
   ):
    server.maintain_known_workers()
    decisions = [args[1] for args, _ in restart.call_args_list if args[0] == 'research-worker-stopped']
    self.assertEqual(decisions, [expected])
 def test_external_cycle_keeps_only_local_liveness_pulse(self):
  with patch('repair_supervision.render_analysis_enabled',return_value=False), \
       patch('repair_supervision.completed') as completed, \
       patch.object(server,'maintain_known_workers') as maintain, \
       patch.object(server,'service_health') as health:
   server._healing_watch_cycle()
  completed.assert_called_once_with();maintain.assert_not_called();health.assert_not_called()
 def test_external_executor_has_no_local_watch_thread(self):
  with patch.dict(server.os.environ, BOB_REPAIR_SUPERVISION_EXECUTOR="external"), patch.object(server.threading,"Thread") as thread:
   server.start_healing_watch()
   thread.assert_not_called()
   state = __import__("repair_supervision").health(False)
   self.assertEqual(state["state"], "external")
   self.assertFalse(state["running"])

 def test_external_health_read_does_not_persist_repair_analysis(self):
  with patch.dict(server.os.environ,{'BOB_REPAIR_SUPERVISION_EXECUTOR':'external'}), \
       patch.object(server.bob_self_healing,'observe') as observe:
   result=server.service_health()
  observe.assert_not_called();self.assertIn('repairSupervision',result)
  self.assertFalse(result['repairSupervision']['renderAnalysisEnabled'])
 def test_local_cycle_preserves_existing_repair_path(self):
  observed={'status':'ok'}
  with patch('repair_supervision.render_analysis_enabled',return_value=True), \
       patch('repair_supervision.completed') as completed, \
       patch.object(server,'maintain_known_workers') as maintain, \
       patch.object(server,'service_health',return_value=observed) as health, \
       patch('market_recovery.tick') as recovery, \
       patch('diagnostic_history.health') as journal:
   server._healing_watch_cycle()
  maintain.assert_called_once_with();recovery.assert_called_once_with()
  health.assert_called_once_with(record_repair=True);journal.assert_called_once_with(observed)
  completed.assert_called_once_with()
if __name__=='__main__':unittest.main()
