/* SoAI - Wizard licensing mutation and document contracts [frontend/assets/ts/core/api/contracts/wizardLicensingMutations.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireFingerprint } from '@core/api/contracts/wizardLicensingContracts.ts';
import { requireString } from '@core/api/contracts/licensingEntitlementContracts.ts';
import type { ApiResponsePayload } from '@core/api/types/payload.ts';
import { assertExactRecordKeys, requireRecord } from '@core/types/payloadRecordReaders.ts';

interface WizardLicensingDocumentResponse {
    schemaVersion: 1;
    edition: 'soai-core' | 'soai-os';
    documentName: string;
    fingerprint: string;
    licenseText: string;
}

const decodeWizardLicensingDocument = (value: ApiResponsePayload): WizardLicensingDocumentResponse => {
    const record = requireRecord(value, 'Wizard licensing document');
    assertExactRecordKeys(record, ['schema_version', 'edition', 'document_name', 'fingerprint', 'license_text'], 'Wizard licensing document');
    if (record['schema_version'] !== 1) throw new TypeError('Wizard licensing document schema must be V1.');
    if (record['edition'] !== 'soai-core' && record['edition'] !== 'soai-os') throw new TypeError('Wizard licensing document edition is invalid.');
    return {
        schemaVersion: 1,
        edition: record['edition'],
        documentName: requireString(record['document_name'], 'Wizard licensing document.document_name'),
        fingerprint: requireFingerprint(record['fingerprint'], 'Wizard licensing document.fingerprint'),
        licenseText: requireString(record['license_text'], 'Wizard licensing document.license_text')
    };
};

export { decodeWizardLicensingDocument };
export type { WizardLicensingDocumentResponse };
