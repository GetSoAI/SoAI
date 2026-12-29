/* SoAI - Course layout and vehicle dynamics for Neon Run [frontend/assets/ts/features/about/neonrun/course.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export type DriveAction = 'left' | 'right' | 'gas' | 'brake';
type Gate = readonly [distance: number, lane: number];
interface Course {
    gates: readonly Gate[];
    arches: readonly Gate[];
    pace: number;
    bend(distance: number): number;
}
export interface Driver {
    route: Course;
    distance: number;
    speed: number;
    offset: number;
    lateral: number;
    elapsed: number;
    bonus: number;
    passed: number;
    impact: number;
    side: number;
    contact: boolean;
    touchedRail: boolean;
    thrust: number;
    rush: number;
    stop: number;
    coast: number;
}

const segmentLength = 150;
const curves = [0, 0.86, -0.72, -0.44, 1, 0.62, -1, 0.78, 0];
const gates: Gate[] = [
    [125, 0],
    [365, -0.5],
    [665, 0.45],
    [905, -0.45],
    [1175, 0.48]
];
export const finish = curves.length * segmentLength;
export const gateRadius = 0.38;
export const railLimit = 0.76;

function course(turns: number[], targets: Gate[], pace: number): Course {
    return {
        gates: targets,
        arches: [...targets, [finish, 0]],
        pace,
        bend(distance: number): number {
            const segment = Math.floor(distance / segmentLength);
            const fraction = (distance % segmentLength) / segmentLength;
            return (turns[segment] ?? 0) * Math.sin(Math.PI * fraction);
        }
    };
}

export const neon = course(curves, gates, 1);
export const midnight = course(
    curves
        .slice()
        .reverse()
        .map((turn) => -turn),
    gates
        .slice()
        .reverse()
        .map(([location, lane]) => [finish - location, -lane]),
    1.28
);

export function createDriver(route: Course): Driver {
    return {
        route,
        distance: 0,
        speed: 0,
        offset: 0,
        lateral: 0,
        elapsed: 0,
        bonus: 0,
        passed: 0,
        impact: 0,
        side: 0,
        contact: false,
        touchedRail: false,
        thrust: 0,
        rush: 0,
        stop: 0,
        coast: 0
    };
}

export function qualifies(driver: Driver): boolean {
    return driver.route === neon && driver.distance >= finish && driver.passed === neon.gates.length && !driver.touchedRail;
}

const approach = (value: number, target: number, rate: number, seconds: number): number => target + (value - target) * Math.exp(-rate * seconds);

export function drive(driver: Driver, pressed: (action: DriveAction) => boolean, seconds: number): void {
    const { pace, gates, bend } = driver.route;
    const braking = pressed('brake');
    const gas = !braking && pressed('gas');
    const boosted = !braking && driver.bonus > 0;
    const target = (boosted ? 78 : gas ? 60 : 34) * pace;
    const power = (boosted ? 36 : gas ? 26 : 17) * pace;
    const ratio = driver.speed / target;
    const acceleration = braking ? -38 * pace : Math.max(-15 * pace, power * (1 - ratio ** 3));
    const drag = driver.contact ? 0.64 * driver.speed : 0;
    driver.speed = Math.max(0, driver.speed + (acceleration - drag) * seconds);
    driver.stop = approach(driver.stop, Number(braking), 32, seconds);
    const jet = !driver.contact && (gas || boosted);
    driver.thrust = approach(driver.thrust, Number(jet), 15, seconds);
    const rush = jet ? Math.min(1, driver.speed / 32) * (boosted ? 1 : 0.73) : 0;
    driver.rush = approach(driver.rush, rush, 7, seconds);
    driver.impact = Math.max(0, driver.impact - seconds * 2);
    driver.bonus = braking ? 0 : Math.max(0, driver.bonus - seconds);
    const steering = Number(pressed('right')) - Number(pressed('left'));
    const speed = driver.speed / (60 * pace);
    const turn = steering * 1.86 * Math.min(1, speed * 2.35);
    const outward = bend(driver.distance) * speed * speed * 0.94;
    const response = braking ? 11 : steering === 0 || steering * driver.lateral < 0 ? 24 : 15;
    driver.lateral = approach(driver.lateral, (turn - outward) * pace, response * pace, seconds);
    if (driver.speed === 0) {
        driver.lateral = driver.rush = driver.thrust = driver.impact = 0;
        driver.stop = 1;
    }
    driver.offset += driver.lateral * seconds;
    if (driver.speed > 0 && Math.abs(driver.offset) >= railLimit) {
        driver.touchedRail = true;
        driver.side = Math.sign(driver.offset);
        driver.offset = driver.side * railLimit;
        if (!driver.contact && !driver.impact) {
            const force = Math.min(1, Math.abs(driver.lateral) * 0.46);
            driver.impact = 0.22 + 0.28 * force;
            driver.speed *= 1 - 0.08 - force * 0.27;
            driver.lateral *= -0.28;
        } else driver.lateral = 0;
        driver.contact = true;
        driver.bonus = 0;
    } else if (Math.abs(driver.offset) < railLimit - 0.03 || driver.lateral * driver.side < -0.08) {
        driver.contact = false;
    }
    const before = driver.distance;
    const travel = driver.speed * seconds;
    driver.distance = Math.min(finish, before + travel);
    driver.elapsed += before + travel > finish ? (finish - before) / driver.speed : seconds;
    for (const [location, lane] of gates) {
        if (before < location && driver.distance >= location && Math.abs(driver.offset - lane) < gateRadius) {
            if (!braking) driver.bonus = 2.2;
            driver.passed++;
        }
    }
}

export function coast(driver: Driver, seconds: number, reduced: boolean): void {
    const rollOut = 11;
    driver.coast = reduced ? 1 : Math.min(1, driver.coast + seconds / 1.35);
    driver.distance = finish + rollOut * (1 - (1 - driver.coast) ** 3);
    const decay = driver.coast === 1 ? 0 : Math.exp(-seconds * 5);
    driver.speed = driver.coast === 1 ? 0 : driver.speed * Math.exp(-seconds * 3.4);
    driver.offset *= decay;
    driver.lateral *= decay;
    driver.rush *= decay;
    driver.stop = 1 - driver.coast;
}
