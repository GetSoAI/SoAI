/* SoAI - Exact stable character alignment [frontend/assets/ts/core/dom/textAlignment.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const matchChangedRegion = (previous: string, next: string, prefix: number, suffix: number): Map<number, number> => {
    const matches = new Map<number, number>();
    const previousMiddle = previous.slice(prefix, previous.length - suffix);
    const nextMiddle = next.slice(prefix, next.length - suffix);
    const previousCharacters = new Set(previousMiddle.split(''));
    const nextCharacters = new Set(nextMiddle.split(''));
    const previousOffsets: number[] = [];
    const nextOffsets: number[] = [];
    for (let offset = 0; offset < previousMiddle.length; offset += 1) if (nextCharacters.has(previousMiddle[offset] ?? '')) previousOffsets.push(offset);
    for (let offset = 0; offset < nextMiddle.length; offset += 1) if (previousCharacters.has(nextMiddle[offset] ?? '')) nextOffsets.push(offset);
    if (previousOffsets.length !== previousMiddle.length || nextOffsets.length !== nextMiddle.length) {
        const filteredPrevious = previousOffsets.map((offset) => previousMiddle[offset]).join('');
        const filteredNext = nextOffsets.map((offset) => nextMiddle[offset]).join('');
        const filteredMatches = matchUnchangedCharacters(filteredPrevious, filteredNext);
        for (const [nextOffset, nextPosition] of nextOffsets.entries()) {
            const previousOffset = filteredMatches.get(nextOffset);
            if (previousOffset === undefined) continue;
            const previousPosition = previousOffsets[previousOffset];
            if (previousPosition === undefined) throw new Error('Character alignment exceeded its filtered source');
            matches.set(prefix + nextPosition, prefix + previousPosition);
        }
        return matches;
    }
    const frontier = new Map<number, number>([[1, 0]]);
    const trace: Map<number, number>[] = [];
    for (let distance = 0; distance <= Math.min(32, previousMiddle.length + nextMiddle.length); distance += 1) {
        trace.push(new Map(frontier));
        for (let diagonal = -distance; diagonal <= distance; diagonal += 2) {
            const followsInsertion = diagonal === -distance || (diagonal !== distance && (frontier.get(diagonal - 1) ?? -Infinity) < (frontier.get(diagonal + 1) ?? -Infinity));
            let previousOffset = followsInsertion ? (frontier.get(diagonal + 1) ?? 0) : (frontier.get(diagonal - 1) ?? 0) + 1;
            let nextOffset = previousOffset - diagonal;
            while (previousOffset < previousMiddle.length && nextOffset < nextMiddle.length && previousMiddle[previousOffset] === nextMiddle[nextOffset]) {
                previousOffset += 1;
                nextOffset += 1;
            }
            frontier.set(diagonal, previousOffset);
            if (previousOffset < previousMiddle.length || nextOffset < nextMiddle.length) continue;
            for (let level = trace.length - 1; level >= 0; level -= 1) {
                const boundary = trace[level];
                const currentDiagonal = previousOffset - nextOffset;
                const inserted = currentDiagonal === -level || (currentDiagonal !== level && (boundary?.get(currentDiagonal - 1) ?? -Infinity) < (boundary?.get(currentDiagonal + 1) ?? -Infinity));
                const priorDiagonal = inserted ? currentDiagonal + 1 : currentDiagonal - 1;
                const priorPrevious = boundary?.get(priorDiagonal) ?? 0;
                const priorNext = priorPrevious - priorDiagonal;
                while (previousOffset > priorPrevious && nextOffset > priorNext) {
                    previousOffset -= 1;
                    nextOffset -= 1;
                    matches.set(prefix + nextOffset, prefix + previousOffset);
                }
                previousOffset = priorPrevious;
                nextOffset = priorNext;
            }
            return matches;
        }
    }
    const align = (previousStart: number, previousEnd: number, nextStart: number, nextEnd: number): void => {
        if (previousStart === previousEnd || nextStart === nextEnd) return;
        if (previousEnd - previousStart === 1) {
            for (let nextOffset = nextStart; nextOffset < nextEnd; nextOffset += 1)
                if (previous[previousStart] === next[nextOffset]) {
                    matches.set(nextOffset, previousStart);
                    return;
                }
            return;
        }
        const middle = Math.floor((previousStart + previousEnd) / 2);
        const nextLength = nextEnd - nextStart;
        const score = (start: number, end: number, reverse: boolean): Uint32Array => {
            const row = new Uint32Array(nextLength + 1);
            if (nextLength > 64) {
                const wordCount = Math.ceil(nextLength / 32);
                const masks = new Map<string, Uint32Array>();
                for (let nextOffset = 0; nextOffset < nextLength; nextOffset += 1) {
                    const character = next[reverse ? nextEnd - nextOffset - 1 : nextStart + nextOffset] ?? '';
                    let mask = masks.get(character);
                    if (!mask) {
                        mask = new Uint32Array(wordCount);
                        masks.set(character, mask);
                    }
                    const word = nextOffset >>> 5;
                    mask[word] = (mask[word] ?? 0) | (1 << (nextOffset & 31));
                }
                const boundary = new Uint32Array(wordCount);
                for (let previousOffset = start; reverse ? previousOffset > end : previousOffset < end; previousOffset += reverse ? -1 : 1) {
                    const character = previous[reverse ? previousOffset - 1 : previousOffset] ?? '';
                    const mask = masks.get(character);
                    let carry = 1;
                    let borrow = 0;
                    for (let word = 0; word < wordCount; word += 1) {
                        const prior = boundary[word] ?? 0;
                        const candidates = ((mask?.[word] ?? 0) | prior) >>> 0;
                        const shifted = ((prior << 1) | carry) >>> 0;
                        carry = prior >>> 31;
                        const difference = candidates - shifted - borrow;
                        borrow = difference < 0 ? 1 : 0;
                        boundary[word] = candidates & ~difference;
                    }
                }
                for (let nextOffset = 1; nextOffset <= nextLength; nextOffset += 1) row[nextOffset] = (row[nextOffset - 1] ?? 0) + (((boundary[(nextOffset - 1) >>> 5] ?? 0) >>> ((nextOffset - 1) & 31)) & 1);
                return row;
            }
            for (let previousOffset = start; reverse ? previousOffset > end : previousOffset < end; previousOffset += reverse ? -1 : 1) {
                let diagonal = 0;
                for (let nextOffset = 1; nextOffset <= nextLength; nextOffset += 1) {
                    const saved = row[nextOffset] ?? 0;
                    const previousCharacter = previous[reverse ? previousOffset - 1 : previousOffset];
                    const nextCharacter = next[reverse ? nextEnd - nextOffset : nextStart + nextOffset - 1];
                    row[nextOffset] = previousCharacter === nextCharacter ? diagonal + 1 : Math.max(saved, row[nextOffset - 1] ?? 0);
                    diagonal = saved;
                }
            }
            return row;
        };
        const left = score(previousStart, middle, false);
        const right = score(previousEnd, middle, true);
        let split = 0;
        let best = -1;
        for (let nextOffset = 0; nextOffset <= nextLength; nextOffset += 1) {
            const length = (left[nextOffset] ?? 0) + (right[nextLength - nextOffset] ?? 0);
            if (length > best) {
                best = length;
                split = nextOffset;
            }
        }
        if (best === 0) return;
        align(previousStart, middle, nextStart, nextStart + split);
        align(middle, previousEnd, nextStart + split, nextEnd);
    };
    align(prefix, previous.length - suffix, prefix, next.length - suffix);
    return matches;
};

const matchUnchangedCharacters = (previous: string, next: string) => {
    const sharedLimit = Math.min(previous.length, next.length);
    let prefixLength = sharedLimit;
    if (!previous.startsWith(next) && !next.startsWith(previous)) {
        prefixLength = 0;
        while (prefixLength < sharedLimit && previous[prefixLength] === next[prefixLength]) prefixLength += 1;
    }
    let suffixLength = 0;
    while (suffixLength < sharedLimit - prefixLength && previous[previous.length - suffixLength - 1] === next[next.length - suffixLength - 1]) suffixLength += 1;
    const suffixStart = next.length - suffixLength;
    const lengthDifference = previous.length - next.length;
    const middle = prefixLength + suffixLength < sharedLimit ? matchChangedRegion(previous, next, prefixLength, suffixLength) : null;
    return {
        prefixLength,
        suffixStart,
        get: (offset: number): number | undefined => {
            if (offset < 0 || offset >= next.length) return undefined;
            if (offset < prefixLength) return offset;
            if (offset >= suffixStart) return offset + lengthDifference;
            return middle?.get(offset);
        }
    };
};

export { matchUnchangedCharacters };
