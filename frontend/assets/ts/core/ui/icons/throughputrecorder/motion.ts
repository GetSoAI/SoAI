/* SoAI - Shared throughput recorder eased motions [frontend/assets/ts/core/ui/icons/throughputrecorder/motion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { RecorderMotion } from '@core/ui/icons/throughputrecorder/types.ts';

const easeOut = (progress: number): number => 1 - (1 - progress) ** 3;

const createRecorderMotion = (value: number): RecorderMotion => ({ from: value, to: value, value, start: 0, duration: 0 });

const advanceRecorderMotion = (motion: RecorderMotion, now: number): boolean => {
    if (motion.value === motion.to) return false;
    const progress = motion.duration ? Math.max(0, (now - motion.start) / motion.duration) : 1;
    if (progress >= 1) {
        motion.value = motion.to;
        return false;
    }
    motion.value = motion.from + (motion.to - motion.from) * easeOut(progress);
    return true;
};

const retargetRecorderMotion = (motion: RecorderMotion, to: number, duration: number, now: number): void => {
    advanceRecorderMotion(motion, now);
    motion.from = motion.value;
    motion.to = to;
    motion.start = now;
    motion.duration = duration;
    if (!duration) motion.value = to;
};

const jumpRecorderMotion = (motion: RecorderMotion, value: number): void => {
    motion.from = value;
    motion.to = value;
    motion.value = value;
    motion.duration = 0;
};

export { advanceRecorderMotion, createRecorderMotion, jumpRecorderMotion, retargetRecorderMotion };
