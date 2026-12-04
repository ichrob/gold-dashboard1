import {WorkerEntrypoint} from 'cloudflare:workers';
import {sourceWindow} from './source-clock.mjs';
import observer, {observe} from './worker.mjs';

export class RuntimeProbe extends WorkerEntrypoint {
  async tick(time) {
    if (!Number.isSafeInteger(time) || Math.abs(Date.now() - time) > 300000) throw Error('Invalid clock');
    let reportFirst;
    const first = new Promise(resolve => { reportFirst = resolve; });
    const samples = sourceWindow(time, this.env.BOB_WORKER_REPAIR_TOKEN, fetch, Date.now, undefined, reportFirst);
    const results = await Promise.allSettled([
      samples.finally(() => reportFirst({outcome:'unavailable'})),
      first.then(receipt => observe(time, this.env.RECEIPTS, fetch, this.env.BOB_WORKER_REPAIR_TOKEN, receipt))
    ]);
    if (results.some(result => result.status === 'rejected')) throw Error('Incomplete observer run');
  }
}

export default observer;
