import {WorkerEntrypoint} from 'cloudflare:workers';
import observer, {observe} from './worker.mjs';

export class RuntimeProbe extends WorkerEntrypoint {
  async tick(time) {
    if (!Number.isSafeInteger(time) || Math.abs(Date.now() - time) > 300000) throw Error('Invalid clock');
    return observe(time, this.env.RECEIPTS, fetch, this.env.BOB_WORKER_REPAIR_TOKEN);
  }
}

export default observer;
