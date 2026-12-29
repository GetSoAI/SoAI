/* SoAI - Dashboard page throughput widget [frontend/assets/ts/pages/dashboard/controllers/dashboardThroughputWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { StoredCycle, type SelectionStorage } from '@core/storage/storedCycle.ts';
import { transitionContentElements } from '@core/animations/contentFadeTransition.ts';
import { narrowHTMLElement } from '@core/dom/narrowElement.ts';
import { applyTextContent } from '@core/dom/textContent.ts';
import type { DashboardHost, DashboardTimerControl } from '@core/edition/dashboardContribution.ts';
import { requirePerformanceNow } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatCompactNumber } from '@core/primitives/compactNumber.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { ClockTicker } from '@core/time/clockTicker.ts';
import { isFiniteNumber, isObject } from '@core/typeGuards.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { createGaugeDial, updateGaugeDial } from '@core/ui/icons/gaugedial/dial.ts';
import { settleGaugeDial } from '@core/ui/icons/gaugedial/runtime.ts';
import type { GaugeDial } from '@core/ui/icons/gaugedial/types.ts';
import { createThroughputRecorder } from '@core/ui/icons/throughputrecorder/recorder.ts';
import { createThroughputRecorderHistory, recordThroughputRecorderHistory } from '@core/ui/icons/throughputrecorder/series.ts';
import type { ThroughputRecorder, ThroughputRecorderCopy } from '@core/ui/icons/throughputrecorder/types.ts';
import { renderSectionButton } from '@core/ui/sectionButton.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { Metrics } from '@features/metrics/public.ts';
import { DASHBOARD_ACTION_THROUGHPUT_METRIC_CYCLE, DASHBOARD_ACTION_THROUGHPUT_VIEW_CYCLE, DASHBOARD_THROUGHPUT_METRIC_TOGGLE_ID } from '@pages/dashboard/actions.ts';
import { THROUGHPUT_METRICS, THROUGHPUT_STATS, resolveThroughputFormatter, resolveThroughputReading, type ThroughputMetric, type ThroughputSample } from '@pages/dashboard/controllers/dashboardThroughputDomain.ts';
import { updateDashboardControls } from '@pages/dashboard/rendering/titlebar/view.ts';

interface DashboardThroughputControllerDependencies {
    host: DashboardHost;
    timers: DashboardTimerControl;
    storage: SelectionStorage;
    getMetrics: () => JsonValue;
    isDestroyed: () => boolean;
}

interface RequestCountSample {
    time: number;
    completed: number;
}

type ThroughputView = 'gauge' | 'recorder';

const REQUESTS_WINDOW_MS = 60_000;
const REQUESTS_MIN_SPAN_MS = 3_000;
const SECOND_MS = 1000;

const toMetrics = (metrics: JsonValue): Metrics => (isObject(metrics) ? metrics : {});

const RECORDER_COPY: ThroughputRecorderCopy = {
    getInspectLabel: () => i18n.t('dashboard.sections.throughput.recorder.inspect'),
    getResetLabel: () => i18n.t('dashboard.sections.throughput.recorder.reset'),
    getNowLabel: () => i18n.t('dashboard.sections.throughput.recorder.now'),
    getMissingLabel: () => i18n.t('common.notAvailableShort'),
    getNoDataLabel: () => i18n.t('common.notAvailable'),
    formatAge: (seconds) => i18n.t('dashboard.sections.throughput.recorder.secondsAgo', { seconds }),
    formatEdge: (seconds) => i18n.t('dashboard.sections.throughput.recorder.secondsBefore', { seconds })
};

class DashboardThroughputController {
    readonly #host: DashboardHost;
    readonly #getMetrics: () => JsonValue;
    readonly #isDestroyed: () => boolean;
    readonly #now = requirePerformanceNow();
    readonly #requestSamples: RequestCountSample[] = [];
    readonly #history = createThroughputRecorderHistory(THROUGHPUT_METRICS.map((metric) => metric.key));
    readonly #ticker: ClockTicker;
    #sample: ThroughputSample | null = null;
    readonly #metric: StoredCycle<ThroughputMetric>;
    readonly #view: StoredCycle<ThroughputView>;
    #dial: GaugeDial | null = null;
    #recorder: ThroughputRecorder | null = null;
    #faceHost: HTMLElement | null = null;

    constructor(dependencies: DashboardThroughputControllerDependencies) {
        this.#host = dependencies.host;
        this.#metric = new StoredCycle(dependencies.storage, 'dashboard_throughput_metric', THROUGHPUT_METRICS);
        this.#view = new StoredCycle(dependencies.storage, 'dashboard_throughput_view', ['gauge', 'recorder']);
        this.#getMetrics = dependencies.getMetrics;
        this.#isDestroyed = dependencies.isDestroyed;
        this.#ticker = new ClockTicker({
            timers: {
                setTimer: (callback, delay, options) => dependencies.timers.setTimer(callback, delay, options),
                clearTimer: (id) => dependencies.timers.clearTimer(id)
            },
            getCadence: () => 'second',
            onTick: (): void => this.#recordStep()
        });
    }

    buildControlsMarkup(): TrustedHtml {
        const next = this.#metric.next;
        const label = i18n.t('dashboard.sections.throughput.switchMetric', { next: next.getName() });
        return renderSectionButton({ id: DASHBOARD_THROUGHPUT_METRIC_TOGGLE_ID, action: DASHBOARD_ACTION_THROUGHPUT_METRIC_CYCLE, label, icon: 'request-distribution-source', pressed: this.#metric.current !== THROUGHPUT_METRICS[0] });
    }

    renderSection(): void {
        if (this.#isDestroyed()) {
            return;
        }
        const content = this.#host.requireUI('dashboard-throughput-content');
        this.#host.replaceElementContent(content, this.#buildMarkup(), { escape: false });
        this.#host.flushDOMUpdates();
        this.#mountFace();
        this.#paint();
        this.#ticker.restart();
    }

    cycleMetric(): void {
        if (this.#isDestroyed() || !this.#faceHost) {
            return;
        }
        const metric = this.#metric.advance();
        const section = this.#host.optionalHTMLElement('.dashboard-section[data-section-id="throughput"] .section-controls');
        if (section) updateDashboardControls(section, this.buildControlsMarkup());
        if (!this.#recorder) {
            this.#transitionFace();
            return;
        }
        this.#recorder.setMetric(metric.key);
        this.#applySubtitle(metric);
    }

    cycleView(): void {
        if (this.#isDestroyed() || !this.#faceHost) {
            return;
        }
        this.#view.advance();
        this.#transitionFace();
    }

    destroy(): void {
        this.#ticker.stop();
        this.#dial = null;
        this.#recorder?.destroy();
        this.#recorder = null;
        this.#faceHost = null;
        this.#sample = null;
        this.#requestSamples.length = 0;
    }

    update(): void {
        if (this.#isDestroyed()) {
            return;
        }
        this.#paint();
    }

    #transitionFace(): void {
        const faceHost = this.#faceHost;
        if (!faceHost) return;
        transitionContentElements({
            elements: [faceHost],
            render: (): void => {
                this.#mountFace();
                this.#paintFace(this.#sample ?? this.#readSample());
                if (this.#dial) settleGaugeDial(this.#dial);
            }
        });
    }

    #readSample(): ThroughputSample {
        const metrics = toMetrics(this.#getMetrics());
        const sample = { metrics, requestsPerSecond: this.#observeRequestRate(metrics.director?.requests?.completed) };
        this.#sample = sample;
        return sample;
    }

    #observeRequestRate(completed: number | undefined): number | null {
        if (!isFiniteNumber(completed)) return null;
        const time = this.#now();
        const samples = this.#requestSamples;
        samples.push({ time, completed });
        while (samples.length > 2 && time - (samples[1]?.time ?? time) >= REQUESTS_WINDOW_MS) samples.shift();
        const oldest = samples[0];
        if (!oldest || time - oldest.time < REQUESTS_MIN_SPAN_MS) return null;
        return Math.max(0, ((completed - oldest.completed) * 1000) / (time - oldest.time));
    }

    #recordStep(): void {
        if (this.#isDestroyed()) return;
        const sample = this.#sample ?? this.#readSample();
        const readings = new Map(THROUGHPUT_METRICS.map((metric) => [metric.key, metric.read(sample)]));
        recordThroughputRecorderHistory(this.#history, readings, Math.floor(Date.now() / SECOND_MS));
        this.#recorder?.advance();
    }

    #buildMarkup(): HTMLElement {
        const wrapper = narrowHTMLElement(this.#host.createElement('div', { className: 'dashboard-throughput' }), 'dashboard throughput wrapper');
        this.#faceHost = narrowHTMLElement(this.#host.createElement('div', { className: 'dashboard-throughput-dial', 'data-action': DASHBOARD_ACTION_THROUGHPUT_VIEW_CYCLE }), 'dashboard throughput face');
        wrapper.append(this.#faceHost, this.#buildStats());
        return wrapper;
    }

    #buildStats(): HTMLElement {
        const stats = narrowHTMLElement(this.#host.createElement('div', { className: 'dashboard-throughput-stats' }), 'dashboard throughput stats');
        for (const stat of THROUGHPUT_STATS) {
            const row = narrowHTMLElement(this.#host.createElement('div', { className: 'dashboard-throughput-stat' }), 'dashboard throughput stat');
            row.append(narrowHTMLElement(this.#host.createElement('div', { className: 'dashboard-throughput-stat-label' }, stat.getLabel()), 'dashboard throughput stat label'), narrowHTMLElement(this.#host.createElement('div', { className: 'dashboard-throughput-stat-value', dataset: { throughputStat: stat.key } }, '0'), 'dashboard throughput stat value'));
            stats.append(row);
        }
        return stats;
    }

    #mountFace(): void {
        const faceHost = this.#faceHost;
        if (!faceHost) return;
        const metric = this.#metric.current;
        this.#dial = null;
        this.#recorder?.destroy();
        this.#recorder = null;
        if (this.#view.current === 'gauge') {
            const dial = createGaugeDial({ label: metric.getUnit(), format: resolveThroughputFormatter(metric), endAt: metric.endPercent, decimals: metric.decimals });
            this.#dial = dial;
            faceHost.replaceChildren(dial.element);
        } else {
            const recorder = createThroughputRecorder({ history: this.#history, metrics: THROUGHPUT_METRICS, metric: metric.key, copy: RECORDER_COPY });
            this.#recorder = recorder;
            faceHost.replaceChildren(recorder.element);
        }
        setTooltipText(faceHost, this.#view.current === 'gauge' ? i18n.t('dashboard.sections.throughput.views.recorder') : i18n.t('dashboard.sections.throughput.views.gauge'));
        this.#applySubtitle(metric);
    }

    #applySubtitle(metric: ThroughputMetric): void {
        const subtitle = this.#host.optionalHTMLElement('.dashboard-section[data-section-id="throughput"] .section-subtitle');
        if (subtitle) applyTextContent(subtitle, metric.getSubtitle());
    }

    #paintFace(sample: ThroughputSample): void {
        if (!this.#dial) return;
        const metric = this.#metric.current;
        updateGaugeDial(this.#dial, resolveThroughputReading(metric, metric.read(sample)));
    }

    #paint(): void {
        const content = this.#host.optionalUI('dashboard-throughput-content');
        if (!content) {
            return;
        }
        const sample = this.#readSample();
        this.#paintFace(sample);
        for (const stat of THROUGHPUT_STATS) {
            const node = this.#host.optionalHTMLElement(`[data-throughput-stat="${stat.key}"]`, content);
            if (node) {
                applyTextContent(node, formatCompactNumber(stat.read(sample.metrics)));
            }
        }
    }
}

export { DashboardThroughputController };
export type { DashboardThroughputControllerDependencies };
