/* SoAI - Settings feature values [frontend/assets/ts/features/settings/externalaccounts/values.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readAllowedStringValue } from '@core/types/payloadValueReaders.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import type { ExternalAccountAuthType, MailProtocol, MailSecurity } from '@core/api/contracts/externalAccountContracts.ts';

const EXTERNAL_ACCOUNT_AUTH_TYPES: readonly ExternalAccountAuthType[] = ['password', 'oauth2'];
const MAIL_PROTOCOLS: readonly MailProtocol[] = ['imap', 'pop3'];
const MAIL_SECURITIES: readonly MailSecurity[] = ['tls', 'starttls'];

const parseExternalAccountAuthType = (value: JsonValue | null | undefined): ExternalAccountAuthType | null => readAllowedStringValue(value, EXTERNAL_ACCOUNT_AUTH_TYPES);

const parseMailProtocol = (value: JsonValue | null | undefined): MailProtocol | null => readAllowedStringValue(value, MAIL_PROTOCOLS);

const parseMailSecurity = (value: JsonValue | null | undefined): MailSecurity | null => readAllowedStringValue(value, MAIL_SECURITIES);

export { parseExternalAccountAuthType, parseMailProtocol, parseMailSecurity };
