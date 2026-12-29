/* SoAI - Studio composer drops, result drags and reference reordering [frontend/assets/ts/pages/studio/controllers/ComposerDragController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { parseRequiredJsonObjectText } from '@core/serialization/json.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { ImageHandoffController } from '@pages/studio/controllers/ImageHandoffController.ts';
import type { ImageInputsController } from '@pages/studio/controllers/ImageInputsController.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';

const OUTPUT_TYPE = 'application/x-soai-studio-output';
const FILES_TYPE = 'Files';

interface ComposerDragHooks {
    readonly jobs: JobsController;
    readonly inputs: ImageInputsController;
    readonly handoff: ImageHandoffController;
}

const elementOf = (event: Event): Element | null => (event.target instanceof Element ? event.target : null);

class ComposerDragController {
    readonly #host: StudioPageHost;
    readonly #hooks: ComposerDragHooks;
    #depth = 0;
    #referenceId: string | null = null;
    #reordering = false;

    constructor(host: StudioPageHost, hooks: ComposerDragHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    attach(signal: AbortSignal): void {
        const root = this.#host.ui.section;
        root.addEventListener('dragstart', (event) => this.#start(event), { signal });
        root.addEventListener('dragenter', (event) => this.#enter(event), { signal });
        root.addEventListener('dragover', (event) => this.#over(event), { signal });
        root.addEventListener('dragleave', (event) => this.#leave(event), { signal });
        root.addEventListener('drop', (event) => this.#drop(event), { signal });
        root.addEventListener('dragend', () => this.#end(), { signal });
    }

    #surface(): HTMLElement | null {
        return optionalStudioChild(this.#host.ui.section, '.studio-pane--composer .studio-surface', HTMLElement);
    }

    #carries(event: Event): event is DragEvent {
        const types = event instanceof DragEvent ? event.dataTransfer?.types : undefined;
        return this.#referenceId === null && types !== undefined && (types.includes(OUTPUT_TYPE) || types.includes(FILES_TYPE));
    }

    #inComposer(event: Event): boolean {
        const surface = this.#surface();
        const target = elementOf(event);
        return surface !== null && target !== null && surface.contains(target);
    }

    #setTarget(active: boolean): void {
        const surface = this.#surface();
        surface?.classList.toggle('is-drop-target', active);
        if (surface !== null) optionalStudioChild(surface, '.ui-file-drop-area', HTMLElement)?.classList.toggle('is-dragover', active);
    }

    #start(event: Event): void {
        if (!(event instanceof DragEvent) || event.dataTransfer === null) return;
        const target = elementOf(event);
        const reference = target?.closest('.studio-reference[draggable="true"]');
        if (reference instanceof HTMLElement) {
            this.#referenceId = reference.dataset['reference'] ?? null;
            event.dataTransfer.effectAllowed = 'move';
            event.dataTransfer.setData('text/plain', this.#referenceId ?? '');
            this.#host.frame(() => reference.classList.add('is-dragging'));
            return;
        }
        const open = target?.closest('.studio-output-open');
        const key = open?.closest('[data-job]');
        const output = open?.closest('[data-output]');
        if (!(open instanceof HTMLElement) || !(key instanceof HTMLElement) || !(output instanceof HTMLElement)) return;
        event.dataTransfer.effectAllowed = 'copy';
        event.dataTransfer.setData(OUTPUT_TYPE, JSON.stringify({ key: key.dataset['job'] ?? '', index: Number(output.dataset['output'] ?? 0) }));
        const image = optionalStudioChild(open, '.studio-output-image', HTMLImageElement) ?? optionalStudioChild(output, '.studio-output-image', HTMLImageElement);
        if (image?.complete === true) event.dataTransfer.setDragImage(image, image.clientWidth / 2, image.clientHeight / 2);
    }

    #enter(event: Event): void {
        if (!this.#carries(event) || !this.#inComposer(event)) return;
        this.#depth += 1;
        this.#setTarget(true);
    }

    #over(event: Event): void {
        if (!(event instanceof DragEvent)) return;
        if (this.#referenceId !== null) {
            this.#reorderOver(event);
            return;
        }
        if (!this.#carries(event) || !this.#inComposer(event)) return;
        event.preventDefault();
        if (event.dataTransfer !== null) event.dataTransfer.dropEffect = 'copy';
    }

    #reorderOver(event: DragEvent): void {
        const over = elementOf(event)?.closest('.studio-reference[data-reference]');
        if (!(over instanceof HTMLElement)) return;
        event.preventDefault();
        if (event.dataTransfer !== null) event.dataTransfer.dropEffect = 'move';
        const id = over.dataset['reference'];
        if (id === this.#referenceId || this.#reordering) return;
        const references = this.#host.state.draft.references;
        const from = references.findIndex((source) => source.id === this.#referenceId);
        const to = references.findIndex((source) => source.id === id);
        this.#reordering = true;
        this.#host.run('StudioReorderReferences', async () => {
            try {
                await this.#hooks.inputs.reorder(from, to, false);
            } finally {
                this.#reordering = false;
            }
        });
    }

    #leave(event: Event): void {
        if (!this.#carries(event) || !this.#inComposer(event)) return;
        this.#depth = Math.max(0, this.#depth - 1);
        if (this.#depth === 0) this.#setTarget(false);
    }

    #drop(event: Event): void {
        if (!(event instanceof DragEvent)) return;
        if (this.#referenceId !== null) {
            event.preventDefault();
            this.#end();
            return;
        }
        if (!this.#carries(event) || !this.#inComposer(event)) return;
        event.preventDefault();
        const raw = event.dataTransfer?.getData(OUTPUT_TYPE) ?? '';
        const files = Array.from(event.dataTransfer?.files ?? []);
        this.#end();
        const upscaling = this.#host.state.mode === 'upscale';
        if (raw === '') {
            if (files.length > 0) this.#hooks.inputs.add(files, upscaling ? 'source' : 'references');
            return;
        }
        this.#host.run('StudioOutputDrop', async () => {
            const payload = parseRequiredJsonObjectText(raw, 'Studio output drag data must be a JSON object');
            const key = payload['key'];
            const index = payload['index'];
            if (typeof key !== 'string' || typeof index !== 'number' || !Number.isSafeInteger(index) || index < 0) return;
            const job = this.#hooks.jobs.byKey(key);
            if (job === null) return;
            if (upscaling) this.#hooks.handoff.upscaleOutput(job, index);
            else this.#hooks.handoff.editOutput(job, index);
        });
    }

    #end(): void {
        this.#depth = 0;
        this.#referenceId = null;
        this.#setTarget(false);
        for (const node of dom.resolveAll('.studio-reference.is-dragging', this.#host.ui.fields)) node.classList.remove('is-dragging');
    }
}

export { ComposerDragController };
