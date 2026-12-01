import {WorkerEntrypoint} from 'cloudflare:workers';
import observer, {observe} from './worker.mjs';

export class RuntimeProbe extends WorkerEntrypoint {
  async tick(time) {
    if (!Number.isSafeInteger(time) || Math.abs(Date.now() - time) > 300000) throw Error('Invalid clock');
    return observe(time, this.env.RECEIPTS);
  }
}

export default observer;
