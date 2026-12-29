/* SoAI - Canonical WebUI username value contract [frontend/assets/ts/core/users/username.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const USERNAME_MIN_LENGTH = 3;
const USERNAME_MAX_LENGTH = 50;
const USERNAME_PATTERN = /^[A-Za-z0-9_.-]*$/;
const isUsernamePrefix = (value: string): boolean => value.length <= USERNAME_MAX_LENGTH && USERNAME_PATTERN.test(value);

const isCanonicalUsernameInput = (value: string): boolean => value.length >= USERNAME_MIN_LENGTH && isUsernamePrefix(value);

const requireCanonicalUsername = (value: string): string => {
    if (!isCanonicalUsernameInput(value)) {
        throw new Error('Username must be 3-50 ASCII letters, numbers, dots, underscores, or hyphens.');
    }
    return value.toLowerCase();
};

export { isUsernamePrefix, isCanonicalUsernameInput, requireCanonicalUsername, USERNAME_MAX_LENGTH, USERNAME_MIN_LENGTH };
