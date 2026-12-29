/* SoAI - Studio task cancellation request state [frontend/assets/ts/pages/studio/state/jobCancellationDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';

const requests = new WeakSet<StudioJob>();

const isCancellationPending = (job: StudioJob): boolean => requests.has(job);
const beginJobCancellation = (job: StudioJob): void => {
    requests.add(job);
};
const endJobCancellation = (job: StudioJob): void => {
    requests.delete(job);
};

export { beginJobCancellation, endJobCancellation, isCancellationPending };
