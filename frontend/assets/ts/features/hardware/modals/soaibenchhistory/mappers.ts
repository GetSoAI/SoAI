/* SoAI - SoAI Bench history modal mapping [frontend/assets/ts/features/hardware/modals/soaibenchhistory/mappers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrimmedString, toTrimmedStringOrNull } from '@core/normalize.ts';
import type { GpuOperationResponse, GpuSoAIBenchHistoryRun } from '@core/api/contracts/hardwareContracts.ts';
import { serializeGpuSoAIBenchHistoryRun } from '@core/api/contracts/hardwareSoAIBenchHistoryContracts.ts';
import type { SoAIBenchHistoryRun, SoAIBenchHistoryTelemetry } from '@features/hardware/modals/soaibenchhistory/types.ts';

const firstNullableText = (...values: (string | null | undefined)[]): string | null => {
    for (const value of values) {
        const parsed = toTrimmedStringOrNull(value);
        if (parsed !== null) {
            return parsed;
        }
    }
    return null;
};

const extractTelemetry = (run: GpuSoAIBenchHistoryRun): SoAIBenchHistoryTelemetry => {
    const summary = run.summary ?? {};
    return {
        overallScore: run.overallScore ?? summary.overallScore ?? null,
        computeScore: run.computeScore ?? summary.computeScore ?? null,
        memoryScore: run.memoryScore ?? summary.memoryScore ?? null,
        aluGops: run.aluGops ?? summary.aluGops ?? null,
        matrixGops: run.matrixGops ?? summary.matrixGops ?? null,
        latencyScore: run.latencyScore ?? summary.latencyScore ?? null,
        latencyUs: run.latencyUs ?? summary.latencyUs ?? null,
        latencyDispatchesPerSecond: run.latencyDispatchesPerSecond ?? summary.latencyDispatchesPerSecond ?? null,
        computeGops: run.computeGops ?? summary.computeGops ?? null,
        memoryGbs: run.memoryGbs ?? summary.memoryGbs ?? null,
        maxTemperatureCelsius: summary.maxTemperatureCelsius ?? summary.temperatureCelsius ?? null,
        avgPowerWatts: summary.avgPowerWatts ?? null,
        maxPowerWatts: summary.maxPowerWatts ?? null,
        coreUtilizationPercent: run.coreUtilizationPercent ?? summary.coreUtilizationPercent ?? summary.utilization ?? null,
        sampleCount: run.sampleCount ?? summary.sampleCount ?? null
    };
};

const normalizeHistoryRun = (value: GpuSoAIBenchHistoryRun): SoAIBenchHistoryRun => {
    const runId = toTrimmedString(value.runId);
    const profile = toTrimmedString(value.profile);
    const status = toTrimmedString(value.status);
    if (!runId) {
        throw new TypeError('SoAI Bench history run must include run_id');
    }
    if (!profile) {
        throw new TypeError('SoAI Bench history run must include profile');
    }
    if (!status) {
        throw new TypeError('SoAI Bench history run must include status');
    }
    const summary = value.summary ?? {};
    return {
        runId,
        profile,
        benchmarkMode: firstNullableText(value.benchmarkMode, summary.benchmarkMode) || 'quick',
        status,
        startedAtMs: value.startedAtMs ?? null,
        durationMs: value.durationMs ?? summary.durationMs ?? null,
        telemetry: extractTelemetry(value),
        leaderboardEligible: value.leaderboardEligible === true,
        leaderboardRejectionReason: firstNullableText(value.leaderboardRejectionReason, summary.leaderboardRejectionReason),
        scoreVariancePercent: value.scoreVariancePercent ?? summary.scoreVariancePercent ?? null,
        phaseVariationPercent: summary.phaseVariationPercent ?? null,
        phaseDriftPercent: summary.phaseDriftPercent ?? null,
        warmupActiveSeconds: summary.warmupActiveSeconds ?? null,
        legacy: value.legacyScore,
        publicationEligible: value.publicationEligible,
        settingsSnapshotAvailable: Object.keys(value.settingsSnapshot).length > 0,
        reasonMessage: toTrimmedStringOrNull(summary.message),
        deadline: { failedPhase: toTrimmedStringOrNull(summary.failedPhase), deadlineSeconds: summary.deadlineSeconds ?? null },
        guidanceMessage: toTrimmedStringOrNull(summary.guidance),
        failureReason: toTrimmedStringOrNull(value.failureReason),
        unsupportedReason: toTrimmedStringOrNull(value.unsupportedReason),
        matchBasis: firstNullableText(value.matchBasis, summary.matchBasis),
        staleHardware: value.staleHardware === true,
        raw: serializeGpuSoAIBenchHistoryRun(value)
    };
};

const normalizeHistoryRuns = (result: GpuOperationResponse): SoAIBenchHistoryRun[] => {
    if (!result.history) throw new TypeError('SoAI Bench history result must include history');
    return result.history.map(normalizeHistoryRun);
};

export { normalizeHistoryRuns };
