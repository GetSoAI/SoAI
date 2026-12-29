/* SoAI - Users and sessions logical search [frontend/assets/ts/pages/settings/controllers/usersmanager/recordSearchState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { SearchWorkBudget } from '@core/search/searchWorkBudget.ts';
import { matchesSearchFilterQuery } from '@core/search/searchQuery.ts';
import { getCurrentLocale } from '@core/languageservice/service.ts';
import { getResolvedLocalizationLocale } from '@core/localization/public.ts';
import type { WebuiSession } from '@core/api/contracts/webuiSessionContracts.ts';
import type { WebuiUser } from '@core/api/contracts/webuiUserContracts.ts';
import { createSessionSearchIndex } from '@pages/settings/controllers/usersmanager/WebuiSessions.ts';
import type { RecordSnapshot } from '@pages/settings/controllers/usersmanager/recordWindowController.ts';

const recordLocale = () => getCurrentLocale() + '|' + getResolvedLocalizationLocale();

const matchingRecords = async <RecordType extends WebuiUser | WebuiSession>(snapshot: RecordSnapshot<RecordType>, query: string, budget: SearchWorkBudget, cache: WeakMap<RecordType, string>, index: (item: RecordType) => string) => {
    const matches: string[] = [];
    for (const [identifier, item] of snapshot.lookup) {
        await budget.checkpoint();
        let text = cache.get(item);
        if (text === undefined) {
            text = index(item);
            cache.set(item, text);
        }
        if (matchesSearchFilterQuery(text, query)) matches.push(identifier);
    }
    return matches;
};

interface SearchInput {
    users: RecordSnapshot<WebuiUser>;
    sessions: RecordSnapshot<WebuiSession>;
    query: string;
    locale: string;
    policy: string;
    index: (user: WebuiUser) => string;
}
interface SearchResult extends SearchInput {
    userIds: readonly string[];
    sessionIds: readonly string[];
}

class RecordSearch {
    readonly #requests = new LatestRequestController();
    #users = new WeakMap<WebuiUser, string>();
    #sessions = new WeakMap<WebuiSession, string>();
    #input: SearchInput | null = null;
    result: SearchResult | null = null;
    get pending(): boolean {
        return this.#input !== this.result;
    }
    update(input: SearchInput, windowRef: Window | null, publish: () => void): Promise<void> | null {
        const previous = this.#input;
        if (previous?.users === input.users && previous.sessions === input.sessions && previous.locale === input.locale && previous.policy === input.policy && previous.query === input.query) return null;
        if (input.locale !== previous?.locale || input.policy !== previous.policy) this.#users = new WeakMap();
        if (input.locale !== previous?.locale) this.#sessions = new WeakMap();
        this.#input = input;
        if (!input.query) {
            this.#requests.invalidate();
            this.#accept(input, input.users.ids, input.sessions.ids);
            return null;
        }
        return this.#requests
            .runLatest(async (run) => {
                try {
                    const budget = new SearchWorkBudget(windowRef, run.signal);
                    const userIds = await matchingRecords(input.users, input.query, budget, this.#users, input.index);
                    const sessionIds = await matchingRecords(input.sessions, input.query, budget, this.#sessions, createSessionSearchIndex);
                    if (run.isCurrent() && recordLocale() === input.locale) this.#accept(input, userIds, sessionIds);
                } catch (error) {
                    if (run.isCurrent()) this.#input = this.result;
                    throw error;
                }
                if (run.isCurrent()) publish();
            })
            .then(() => undefined);
    }
    #accept(input: SearchInput, userIds: readonly string[], sessionIds: readonly string[]): void {
        this.result = { ...input, userIds, sessionIds };
        this.#input = this.result;
    }
    dispose(): void {
        this.#requests.invalidate();
        this.#input = null;
        this.result = null;
        this.#users = new WeakMap();
        this.#sessions = new WeakMap();
    }
}

export { RecordSearch, matchingRecords, recordLocale };
