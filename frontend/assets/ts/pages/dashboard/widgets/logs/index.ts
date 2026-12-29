/* SoAI - Dashboard page logs entry [frontend/assets/ts/pages/dashboard/widgets/logs/index.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';
import { i18n } from '@core/i18n/index.ts';
import type { LogEntry, ValidationResult } from '@core/logvalidation/types.ts';
import { getLogStreamFailureMessage, shouldPresentTerminalLogFailure, type LogStreamEvent } from '@features/logging/public.ts';
import { DashboardLogsStreamController } from '@pages/dashboard/widgets/logs/effects.ts';
import { DashboardLogsState } from '@pages/dashboard/widgets/logs/state.ts';
import type { DashboardLogsDependencies, DashboardLogsHost, LogValidator } from '@pages/dashboard/widgets/logs/types.ts';
import { DashboardLogsView } from '@pages/dashboard/widgets/logs/view.ts';

class DashboardLogs {
    readonly #host: DashboardLogsHost;
    readonly #validator: LogValidator;
    readonly #state: DashboardLogsState;
    readonly #view: DashboardLogsView;
    readonly #streamController: DashboardLogsStreamController;
    #logView: ReturnType<DashboardLogsView['createLogStreamView']>;

    constructor({ host, validator }: DashboardLogsDependencies) {
        this.#host = host;
        this.#validator = validator;
        this.#state = new DashboardLogsState({ storageGet: this.#host.storageGet, storageSet: this.#host.storageSet });
        this.#view = new DashboardLogsView(host);
        this.#logView = this.#createLogStreamView();
        this.#streamController = new DashboardLogsStreamController({
            host: this.#host,
            getReplayLimit: (): number => this.#state.lineLimit,
            onStreamEvent: (event: LogStreamEvent): void => {
                this.#logView.handleStreamEvent({ ...event });
                if (shouldPresentTerminalLogFailure(event)) this.#host.showNotification(getLogStreamFailureMessage(event.code, event.traceId), 'error');
            }
        });
    }

    #createLogStreamView(): ReturnType<DashboardLogsView['createLogStreamView']> {
        return this.#view.createLogStreamView({
            validateEntry: (entry: JsonValue | LogEntry | null | undefined): entry is LogEntry => this.validateEntry(entry),
            getLineLimit: (): number => this.#state.lineLimit
        });
    }

    mount(content: HTMLElement): void {
        this.#view.mount(content);
        this.#view.applyFontScale(this.#state.fontScale);
        this.#view.renderPlaceholder(i18n.t('dashboard.sections.logs.connecting'));
        if (this.#logView.getEntryCount() > 0) {
            this.render();
        }
    }

    adjustFont(delta: number): void {
        this.#view.applyFontScale(this.#state.adjustFont(delta));
    }

    render(): void {
        this.#logView.renderBuffer();
    }

    activate(): Promise<void> {
        return this.#streamController.activate();
    }

    deactivate(): void {
        this.#streamController.deactivate();
        this.#logView.withdraw();
    }

    validateEntry(entry: JsonValue | LogEntry | null | undefined): entry is LogEntry {
        if (!entry) {
            this.#host.logError('Invalid log entry: null or undefined');
            return false;
        }
        const validation: ValidationResult = this.#validator.validateLogEntry(entry);
        if (!validation.valid) {
            this.#host.logError(`Invalid log entry: ${validation.errors.join(', ')}`);
            return false;
        }
        return true;
    }

    destroy(): void {
        this.deactivate();
        this.#logView.destroy();
        this.#logView = this.#createLogStreamView();
        this.#view.clearContentNode();
    }
}

export { DashboardLogs };
