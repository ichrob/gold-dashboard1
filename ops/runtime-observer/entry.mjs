import {WorkerEntrypoint} from 'cloudflare:workers';
import {sourceWindow} from './source-clock.mjs';
import observer, {observe} from './worker.mjs';

export class RuntimeProbe extends WorkerEntrypoint {
  async tick(time) {
    if (!Number.isSafeInteger(time) || Math.abs(Date.now() - time) > 300000) throw Error('Invalid clock');
    const results = await Promise.allSettled([
      observe(time, this.env.RECEIPTS, fetch, this.env.BOB_WORKER_REPAIR_TOKEN),
      sourceWindow(time, this.env.BOB_WORKER_REPAIR_TOKEN)
    ]);
    if (results.some(result => result.status === 'rejected')) throw Error('Incomplete observer run');
  }
}

export default observer;
