/* SoAI - Curved glass towers framing the neon course [frontend/assets/ts/features/about/neonrun/boulevard.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export function paintBoulevard(brush: CanvasRenderingContext2D, width: number, height: number, side: number, accent: string, random: () => number): void {
    function glassTower(left: number, breadth: number, rise: number, curved: boolean): void {
        const top = height - rise;
        const corner = left + breadth * 0.72;
        const pitch = curved ? 0.31 : -0.34;
        const floors = Math.max(6, breadth * 0.085);
        function roof(position: number): number {
            return top + breadth * pitch * (curved ? position ** 2 : position);
        }
        function band(level: number, thickness: number, fill: string | CanvasGradient): void {
            brush.beginPath();
            brush.moveTo(left, top + level);
            brush.quadraticCurveTo(left + breadth * 0.5, roof(curved ? 0 : 0.5) + level, left + breadth, roof(1) + level);
            brush.lineTo(left + breadth, roof(1) + level + thickness);
            brush.quadraticCurveTo(left + breadth * 0.5, roof(curved ? 0 : 0.5) + level + thickness, left, top + level + thickness);
            brush.fillStyle = fill;
            brush.fill();
        }
        const glass = brush.createLinearGradient(left, 0, left + breadth, 0);
        for (const [position, tone] of [
            [0, '#13122c'],
            [0.32, '#060820'],
            [0.4, '#1c2443'],
            [0.7, '#342044'],
            [0.72, '#06081c'],
            [0.95, '#131428'],
            [1, accent + 'ae']
        ] satisfies [number, string][]) {
            glass.addColorStop(position, tone);
        }
        band(0, rise + breadth, glass);
        brush.save();
        brush.beginPath();
        brush.rect(left, top + breadth * 0.33, breadth * 0.72, rise);
        brush.clip();
        const sunsetLevel = Math.max(top + breadth * 0.44, height * (0.45 + random() * 0.32));
        const reflection = brush.createLinearGradient(left, sunsetLevel - breadth * 0.22, left + breadth * 0.11, sunsetLevel + breadth * 0.24);
        for (const [stop, tone] of [
            [0, '#ff067100'],
            [0.37, '#fc1c7580'],
            [0.48, '#ff8059d9'],
            [0.53, '#ff4775a8'],
            [0.71, '#e4318b52'],
            [1, '#ff328700']
        ] satisfies [number, string][]) {
            reflection.addColorStop(stop, tone);
        }
        brush.fillStyle = reflection;
        brush.fillRect(left, top, breadth, rise);
        brush.restore();
        const pane = Math.max(3, breadth / 12);
        for (let column = 0; column < breadth; column += pane) {
            const start = roof(column / breadth);
            brush.fillStyle = random() > 0.6 ? '#01041388' : '#836a9a27';
            brush.fillRect(left + column, start, pane, height - start);
            brush.fillStyle = '#030717ba';
            brush.fillRect(left + column, start, 1, height - start);
            for (let row = start + floors; row < height; row += floors) {
                if (random() > 0.14 && !(curved && row < start + floors * 2)) continue;
                brush.fillStyle = random() > 0.37 ? '#ffbb73da' : '#ffecb3';
                brush.fillRect(left + column + 1, row + 0.7, pane * 0.64, 1.3);
            }
        }
        for (let level = floors; level < rise + breadth; level += floors) band(level, 0.95, '#03071dcc');
        brush.fillStyle = '#04071e';
        brush.fillRect(corner, roof(0.72), breadth * 0.045, rise + breadth);
        band(-3, 4, '#07061a');
        for (const [weight, shade] of [
            [12, accent + '18'],
            [6, accent + '46'],
            [2.4, accent],
            [0.86, '#fff9fc']
        ] satisfies [number, string][]) {
            band(2 - weight / 2, weight, shade);
            if (!curved) {
                brush.fillStyle = shade;
                brush.fillRect(left + breadth - weight / 2, roof(1), weight, rise + breadth);
            }
        }
        if (curved) band(floors * 2, 2, '#121128');
    }

    glassTower(width * 0.138, width * 0.076, height * (side < 0 ? 0.63 : 0.54), false);
    glassTower(width * 0.018, width * 0.135, height * 1.04, false);
    glassTower(width * 0.163, width * 0.084, height * 0.32, true);
    glassTower(-width * 0.028, width * 0.176, height * (side < 0 ? 0.75 : 0.81), true);
    glassTower(-width * 0.023, width * 0.207, height * 0.36, true);
}
