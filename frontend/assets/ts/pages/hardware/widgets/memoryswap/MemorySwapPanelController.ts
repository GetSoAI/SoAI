/* SoAI - Hardware page widgets memory swap panel controller [frontend/assets/ts/pages/hardware/widgets/memoryswap/MemorySwapPanelController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isHardwareObservationFresh, resolveHardwareObservation, shouldDimHardwareObservation } from '@core/api/contracts/hardwareComponentObservationContracts.ts';
import { serverEpochMs } from '@core/time/clock.ts';

import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { i18n } from '@core/i18n/index.ts';
import type { HardwareProcessesResource } from '@core/realtime/streammanager/resources/resourceValueContracts.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { buildMemorySwapRenderModel } from '@pages/hardware/widgets/memoryswap/mappers.ts';
import { playProcessHandoff } from '@pages/hardware/widgets/memoryswap/effects.ts';
import { createMemorySwapPanel, renderMemorySwapGauges, renderMemorySwapPanel, renderMemorySwapProcesses } from '@pages/hardware/widgets/memoryswap/view.ts';
import type { HardwarePageSnapshot } from '@pages/hardware/types.ts';
import type { MemorySwapMode, MemorySwapPanelHost, MemorySwapPanelSurfaces, MemorySwapRenderModel } from '@pages/hardware/widgets/memoryswap/types.ts';
import type { ProcessRecord } from '@pages/hardware/widgets/processes/types.ts';

class MemorySwapPanelController {
    readonly #host: MemorySwapPanelHost;
    #staleCounts: Record<string, number> = {};
    #mode: MemorySwapMode = 'ram';
    #snapshot: HardwarePageSnapshot | null = null;
    #processes: ProcessRecord[] = [];
    #processDataReady = false;
    #canViewProcesses = false;
    #toggle: HTMLElement | null = null;
    #surfaces: MemorySwapPanelSurfaces | null = null;
    #model: MemorySwapRenderModel | null = null;
    #handoffSequence = 0;
    #handoffActive = false;

    constructor(host: MemorySwapPanelHost) {
        this.#host = host;
    }

    initialize(): void {
        const content = this.#host.optionalHTMLElement('hardwareMemorySwapContent');
        const toggle = this.#host.optionalHTMLElement('hardwareMemorySwapToggle');
        if (!content || !toggle) {
            throw new Error('Hardware Memory panel DOM is incomplete');
        }
        this.#toggle = toggle;
        this.#surfaces = createMemorySwapPanel(this.#host, content);
        this.#render();
    }

    setProcessPermission(canViewProcesses: boolean): void {
        this.#canViewProcesses = canViewProcesses;
        if (!canViewProcesses) {
            this.#processes = [];
            this.#processDataReady = false;
        }
        this.#render();
    }

    handleSnapshot(snapshot: HardwarePageSnapshot): void {
        this.#snapshot = snapshot;
        for (const component of ['memory', 'swap']) this.#staleCounts[component] = isHardwareObservationFresh(resolveHardwareObservation(snapshot, component)) ? 0 : (this.#staleCounts[component] ?? 0) + 1;
        this.#render();
    }

    handleProcessResourceUpdate(processes: HardwareProcessesResource): void {
        if (!this.#canViewProcesses) {
            this.#processes = [];
            this.#processDataReady = false;
            this.#render();
            return;
        }
        this.#processes = processes;
        this.#processDataReady = true;
        this.#render();
    }

    resetProcessData(): void {
        this.#processes = [];
        this.#processDataReady = false;
        this.#render();
    }

    toggleMode(): void {
        this.#mode = this.#mode === 'ram' ? 'swap' : 'ram';
        this.#render(true);
    }

    dispose(): void {
        this.#snapshot = null;
        this.#staleCounts = {};
        this.#processes = [];
        this.#processDataReady = false;
        this.#toggle = null;
        this.#surfaces = null;
        this.#model = null;
        this.#handoffSequence += 1;
        this.#handoffActive = false;
    }

    #render(animate: boolean = false): void {
        const toggle = this.#toggle;
        const surfaces = this.#surfaces;
        if (!toggle || !surfaces) {
            return;
        }
        const model = buildMemorySwapRenderModel({
            snapshot: this.#snapshot,
            mode: this.#mode,
            processes: this.#processes,
            processDataReady: this.#processDataReady,
            canViewProcesses: this.#canViewProcesses
        });
        const interval = this.#snapshot?.capabilities.monitoringIntervalMs ?? 1000;
        if (this.#snapshot) {
            model.ramUsage.stale = shouldDimHardwareObservation(resolveHardwareObservation(this.#snapshot, 'memory'), this.#staleCounts['memory'] ?? 0, serverEpochMs(), interval);
            model.swapUsage.stale = shouldDimHardwareObservation(resolveHardwareObservation(this.#snapshot, 'swap'), this.#staleCounts['swap'] ?? 0, serverEpochMs(), interval);
        }
        const toggleLabel = this.#mode === 'ram' ? i18n.t('hardware.cards.memorySwap.actions.showSwap') : i18n.t('hardware.cards.memorySwap.actions.showRam');
        toggle.setAttribute('aria-label', toggleLabel);
        setTooltipText(toggle, toggleLabel);
        toggle.setAttribute('aria-pressed', this.#mode === 'swap' ? 'true' : 'false');
        this.#model = model;
        if (animate) {
            terminateHandledPromise(this.#playHandoff(surfaces, model));
            return;
        }
        if (this.#handoffActive) {
            renderMemorySwapGauges(this.#host, surfaces, model);
            return;
        }
        renderMemorySwapPanel(this.#host, surfaces, model);
    }

    async #playHandoff(surfaces: MemorySwapPanelSurfaces, model: MemorySwapRenderModel): Promise<void> {
        const sequence = ++this.#handoffSequence;
        const isCurrent = (): boolean => sequence === this.#handoffSequence;
        this.#handoffActive = true;
        renderMemorySwapGauges(this.#host, surfaces, model);
        await playProcessHandoff(surfaces.processes, () => renderMemorySwapProcesses(this.#host, surfaces, this.#model ?? model, false), isCurrent);
        if (isCurrent()) this.#handoffActive = false;
    }
}

export { MemorySwapPanelController };
