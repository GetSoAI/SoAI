/* SoAI - Neon Run time trial, driving controls and lifecycle [frontend/assets/ts/features/about/neonrun/run.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { isReducedAnimationScope, REDUCED_MOTION_MEDIA_QUERY, scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { dom, narrowButton } from '@core/dom/dom.ts';
import { getCancelAnimationFrame, getMatchMedia, getRequestAnimationFrame, getWindow, requirePerformanceNow } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { EVENT_CHANGE } from '@core/languageservice/constants.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { formatLocalizedNumber, formatWindSpeed, getLocalizationSnapshot, LOCALIZATION_CHANGED_EVENT, milesPerHourToKilometersPerHour } from '@core/localization/public.ts';
import { type DriveAction, coast, createDriver, drive, finish, midnight, neon, qualifies } from '@features/about/neonrun/course.ts';
import { createScene } from '@features/about/neonrun/scene.ts';

type RunState = 'ready' | 'paused' | 'running' | 'coasting' | 'finished' | 'opening' | 'revealing';
const keys: Partial<Record<string, DriveAction>> = {
    ArrowUp: 'gas',
    KeyW: 'gas',
    ArrowDown: 'brake',
    KeyS: 'brake',
    ArrowLeft: 'left',
    KeyA: 'left',
    ArrowRight: 'right',
    KeyD: 'right'
};
const clock = (seconds: number): string => Math.floor(seconds / 60) + ':' + ((Math.floor(seconds * 10) % 600) / 10).toFixed(1).padStart(4, '0');
function distanceLabel(meters: number): string {
    const imperial = getLocalizationSnapshot().measurementUnits === 'imperial';
    const kilometers = meters / 1000;
    return formatLocalizedNumber(imperial ? kilometers / milesPerHourToKilometersPerHour(1) : kilometers, {
        style: 'unit',
        unit: imperial ? 'mile' : 'kilometer',
        maximumFractionDigits: 2
    });
}
export function mountRun(modal: HTMLElement, signal: AbortSignal): void {
    const find = (selector: string): HTMLElement => {
        const element = dom.resolve(selector, modal);
        if (!(element instanceof HTMLElement)) throw new Error(`Required Neon Run element missing: ${selector}`);
        return element;
    };
    const stage = find('.easter-egg-scene');
    const portal = find('.neon-portal');
    const passage = find('.neon-passage');
    const aperture = find('.neon-aperture');
    const title = find('.neon-title');
    const meter = find('.neon-meter');
    const speedometer = find('.neon-meter b');
    const unit = find('.neon-meter span');
    const timer = find('time');
    const status = find('.neon-targets');
    const go = narrowButton(find('.neon-go'), 'Start');
    const label = find('.neon-go span');
    const guide = find('.neon-guide');
    const pauseButton = find('.neon-pause');
    const controls = new Map<HTMLElement, DriveAction>();
    for (const action of ['left', 'right', 'brake', 'gas'] satisfies DriveAction[]) {
        controls.set(find(`[data-drive="${action}"]`), action);
    }
    const held = new Map<string | number, DriveAction>();
    const requestFrame = getRequestAnimationFrame();
    const cancelFrame = getCancelAnimationFrame();
    const now = requirePerformanceNow();
    const motion = getMatchMedia()(REDUCED_MOTION_MEDIA_QUERY);
    const touch = getMatchMedia()('(pointer: coarse)');
    let reduced = isReducedAnimationScope(stage);
    let driver = createDriver(neon);
    let state: RunState = 'ready';
    let frame = 0;
    let previous = 0;
    let coverDuration = 0;
    const paint = createScene(find, signal, draw);
    function update(element: HTMLElement, value: string): void {
        if (element.textContent !== value) element.textContent = value;
    }
    function instruments(): void {
        const elapsed = clock(driver.elapsed);
        const count = driver.passed + ' / ' + driver.route.gates.length;
        update(timer, elapsed);
        update(status, count);
        const speed = driver.speed * 3.6;
        const [digits, speedUnit] = formatWindSpeed(speed, 0).split(' ');
        if (!digits || !speedUnit) throw new Error('Speed format missing value or unit');
        update(speedometer, digits);
        update(unit, speedUnit);
        meter.classList.toggle('warm', speed >= 170 && speed < 235);
        meter.classList.toggle('hot', speed >= 235);

        if (state === 'ready') {
            const hint = touch.matches ? i18n.t('about.easterEgg.touch') : i18n.t('about.easterEgg.keyboard');
            update(guide, distanceLabel(finish) + ' · ' + hint);
            update(label, i18n.t('about.easterEgg.start'));
        } else if (state === 'paused') {
            update(guide, elapsed + ' · ' + distanceLabel(driver.distance) + ' / ' + distanceLabel(finish));
            update(label, i18n.t('about.easterEgg.resume'));
        } else if (state === 'coasting' || state === 'finished') {
            update(guide, elapsed + ' · ' + count);
            update(label, i18n.t('about.easterEgg.again'));
        }
    }

    function draw(): void {
        instruments();
        paint(driver, reduced);
        stage.classList.toggle('boost', state === 'running' && driver.bonus > 0 && driver.stop < 0.1);
    }

    function crossing(): boolean {
        return state === 'opening' || state === 'revealing';
    }

    function acceptsInput(): boolean {
        return state === 'running' || crossing();
    }

    function enter(next: RunState): void {
        state = next;
        const running = state === 'running';
        const finished = state === 'coasting' || state === 'finished';
        if (!acceptsInput()) {
            held.clear();
            for (const button of controls.keys()) button.classList.remove('held');
            stage.classList.remove('boost');
        }
        stage.classList.toggle('racing', running);
        stage.classList.toggle('finished', finished || state === 'opening');
        stage.classList.toggle('all-gates', state === 'finished' && driver.passed === driver.route.gates.length);
        stage.classList.toggle('crossing', crossing());
        stage.classList.toggle('midnight', driver.route === midnight);
        setPresenceHidden(portal, state !== 'finished' || !qualifies(driver), { animate: false });
        go.disabled = state === 'coasting' || crossing();
    }

    function pause(): void {
        if (!acceptsInput()) return;
        cancelFrame(frame);
        if (state === 'opening') driver = createDriver(midnight);
        enter('paused');
        draw();
    }

    function start(): void {
        if (state !== 'ready' && state !== 'paused' && state !== 'finished') return;
        if (state === 'finished') driver = createDriver(driver.route);
        launch();
    }

    function launch(): void {
        enter('running');
        stage.focus({ preventScroll: true });
        draw();
        previous = now();
        frame = requestFrame(tick);
    }

    function openPortal(): void {
        if (state !== 'finished' || !qualifies(driver)) return;
        const center = measureLayoutBox(portal);
        const scene = measureLayoutBox(stage);
        coverDuration = scaleAnimationDurationMs(680, stage) / 1000;
        dom.setStyle(aperture, 'left', ((center.left + center.width / 2 - scene.left) / scene.width) * 100 + '%');
        dom.setStyle(aperture, 'top', ((center.top + center.height / 2 - scene.top) / scene.height) * 100 + '%');
        enter('opening');
        stage.focus({ preventScroll: true });
        previous = now();
        transition(previous);
    }

    function transition(timestamp: number): void {
        const seconds = (timestamp - previous) / 1000;
        const duration = coverDuration * (2.4 / 0.68);
        const covered = reduced || seconds >= coverDuration;
        if (covered && state === 'opening') {
            driver = createDriver(midnight);
            enter('revealing');
            draw();
        }
        if (reduced || seconds >= duration) {
            launch();
            return;
        }
        const expansion = Math.max(0, Math.min(1, seconds / coverDuration));
        dom.setStyle(aperture, 'transform', 'scale(' + (0.08 + 5.6 * expansion ** 2.5) + ')');
        dom.setStyle(passage, 'opacity', String(Math.min(1, (duration - seconds) / 0.75)));
        dom.setStyle(title, 'opacity', String(Math.max(0, Math.min(1, (seconds - 0.45) * 3.5))));
        dom.setStyle(title, 'transform', 'scale(' + (0.9 + seconds * 0.07) + ')');
        frame = requestFrame(transition);
    }

    function tick(timestamp: number): void {
        const delta = (timestamp - previous) / 1000;
        if (delta >= 0.032) {
            previous = timestamp;
            if (state === 'running' && delta > 0.45) return pause();
            const stopped = driver.speed === 0 && driver.stop === 1;
            let remaining = delta;
            while (remaining > 0 && state === 'running') {
                const step = Math.min(remaining, 1 / 60);
                drive(driver, pressed, step);
                remaining -= step;
                if (driver.distance >= finish) {
                    enter('coasting');
                    driver.bonus = driver.impact = driver.thrust = 0;
                    driver.contact = false;
                }
            }
            if (state === 'coasting') {
                coast(driver, remaining, reduced);
                if (driver.coast === 1) enter('finished');
            }
            if (stopped && driver.speed === 0) update(timer, clock(driver.elapsed));
            else draw();
            if (state === 'finished') return;
        }
        frame = requestFrame(tick);
    }

    function pressed(action: DriveAction): boolean {
        for (const value of held.values()) if (value === action) return true;
        return false;
    }
    function input(id: string | number, action?: DriveAction): void {
        if (action) {
            if (state === 'ready' || state === 'paused') start();
            if (!acceptsInput()) return;
            held.set(id, action);
        } else if (!held.delete(id)) return;
        for (const [button, control] of controls) button.classList.toggle('held', pressed(control));
    }
    modal.addEventListener(
        'keydown',
        (event) => {
            if (event.altKey || event.ctrlKey || event.metaKey || event.isComposing) return;
            const action = keys[event.code];
            if (action) {
                event.preventDefault();
                if (!event.repeat) input(event.code, action);
            } else if (!event.repeat && (event.code === 'KeyP' || (event.target === stage && ['Space', 'Enter'].includes(event.code)))) {
                event.preventDefault();
                if (acceptsInput()) pause();
                else start();
            }
        },
        { signal }
    );
    modal.addEventListener('keyup', (event) => input(event.code), { signal });
    go.addEventListener('click', start, { signal });
    pauseButton.addEventListener('click', pause, { signal });
    const view = getWindow();
    view.addEventListener('blur', pause, { signal });
    stage.ownerDocument.addEventListener(
        'visibilitychange',
        () => {
            if (stage.ownerDocument.hidden) pause();
        },
        { signal }
    );
    for (const [button, action] of controls) {
        button.addEventListener(
            'pointerdown',
            (event) => {
                if (event.button !== 0) return;
                event.preventDefault();
                button.setPointerCapture(event.pointerId);
                input(event.pointerId, action);
            },
            { signal }
        );
        const release = (event: PointerEvent): void => input(event.pointerId);
        button.addEventListener('pointerup', release, { signal });
        button.addEventListener('pointercancel', release, { signal });
        button.addEventListener('lostpointercapture', release, { signal });
    }
    view.addEventListener(LOCALIZATION_CHANGED_EVENT, instruments, { signal });
    view.addEventListener(EVENT_CHANGE, instruments, { signal });
    touch.addEventListener('change', instruments, { signal });
    portal.addEventListener('click', openPortal, { signal });
    motion.addEventListener(
        'change',
        () => {
            reduced = isReducedAnimationScope(stage);
            draw();
        },
        { signal }
    );
    signal.addEventListener('abort', () => cancelFrame(frame), { once: true });
    enter('ready');
    draw();
}
