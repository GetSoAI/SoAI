/* SoAI - Frontend OS network response contracts [frontend/assets/ts/core/api/contracts/osNetworkContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeApiContractArray } from '@core/api/contracts/apiContractArrays.ts';
import type { ApiResponsePayload } from '@core/api/types/payload.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredFiniteNumberValue } from '@core/types/payloadNumberReaders.ts';
import { readRequiredBooleanValue, readRequiredStringValue, readNullableStringValue } from '@core/types/payloadValueReaders.ts';

interface OsNetworkDevice {
    device: string;
    deviceType: string | null;
    state: string | null;
    connection: string | null;
    ipv4Addresses: string[];
    ipv4Gateway: string | null;
    ipv4Dns: string[];
    ipv6Addresses: string[];
    ipv6Gateway: string | null;
    ipv6Dns: string[];
}
interface OsNetworkConnection {
    connectionId: string;
    name: string;
    connectionType: string;
    device: string | null;
    state: string | null;
    active: boolean;
    profileEditable: boolean;
}
interface OsNetworkConnectionProfile {
    connectionId: string;
    name: string;
    connectionType: string;
    autoconnect: boolean;
    ipv4Method: 'auto' | 'manual';
    ipv4Addresses: string[];
    ipv4Gateway: string;
    ipv4Dns: string[];
    ipv6Method: 'auto' | 'manual';
    ipv6Addresses: string[];
    ipv6Gateway: string;
    ipv6Dns: string[];
}
interface OsNetworkStatusResponse {
    timestampMs: number;
    devices: OsNetworkDevice[];
    connections: OsNetworkConnection[];
}
interface OsNetworkConnectionsResponse {
    connections: OsNetworkConnection[];
}
interface OsNetworkDevicesResponse {
    devices: OsNetworkDevice[];
}
interface OsNetworkProfileResponse {
    profile: OsNetworkConnectionProfile;
}

const decodeDevice = (value: ApiResponsePayload, label: string): OsNetworkDevice => {
    const record = requireRecord(value, label);
    return {
        device: readRequiredStringValue(record['device'], `${label}.device`),
        deviceType: readNullableStringValue(record['device_type'] ?? null, `${label}.device_type`),
        state: readNullableStringValue(record['state'] ?? null, `${label}.state`),
        connection: readNullableStringValue(record['connection'] ?? null, `${label}.connection`),
        ipv4Addresses: decodeApiContractArray(record['ipv4_addresses'], `${label}.ipv4_addresses`, readRequiredStringValue),
        ipv4Gateway: readNullableStringValue(record['ipv4_gateway'] ?? null, `${label}.ipv4_gateway`),
        ipv4Dns: decodeApiContractArray(record['ipv4_dns'], `${label}.ipv4_dns`, readRequiredStringValue),
        ipv6Addresses: decodeApiContractArray(record['ipv6_addresses'], `${label}.ipv6_addresses`, readRequiredStringValue),
        ipv6Gateway: readNullableStringValue(record['ipv6_gateway'] ?? null, `${label}.ipv6_gateway`),
        ipv6Dns: decodeApiContractArray(record['ipv6_dns'], `${label}.ipv6_dns`, readRequiredStringValue)
    };
};
const decodeConnection = (value: ApiResponsePayload, label: string): OsNetworkConnection => {
    const record = requireRecord(value, label);
    return { connectionId: readRequiredStringValue(record['connection_id'], `${label}.connection_id`), name: readRequiredStringValue(record['name'], `${label}.name`), connectionType: readRequiredStringValue(record['connection_type'], `${label}.connection_type`), device: readNullableStringValue(record['device'] ?? null, `${label}.device`), state: readNullableStringValue(record['state'] ?? null, `${label}.state`), active: readRequiredBooleanValue(record['active'], `${label}.active`), profileEditable: readRequiredBooleanValue(record['profile_editable'], `${label}.profile_editable`) };
};
const method = (value: ApiResponsePayload, label: string): 'auto' | 'manual' => {
    if (value !== 'auto' && value !== 'manual') throw new TypeError(`${label} must be auto or manual`);
    return value;
};
const decodeProfile = (value: ApiResponsePayload, label: string): OsNetworkConnectionProfile => {
    const record = requireRecord(value, label);
    return {
        connectionId: readRequiredStringValue(record['connection_id'], `${label}.connection_id`),
        name: readRequiredStringValue(record['name'], `${label}.name`),
        connectionType: readRequiredStringValue(record['connection_type'], `${label}.connection_type`),
        autoconnect: readRequiredBooleanValue(record['autoconnect'], `${label}.autoconnect`),
        ipv4Method: method(record['ipv4_method'], `${label}.ipv4_method`),
        ipv4Addresses: decodeApiContractArray(record['ipv4_addresses'], `${label}.ipv4_addresses`, readRequiredStringValue),
        ipv4Gateway: readRequiredStringValue(record['ipv4_gateway'], `${label}.ipv4_gateway`),
        ipv4Dns: decodeApiContractArray(record['ipv4_dns'], `${label}.ipv4_dns`, readRequiredStringValue),
        ipv6Method: method(record['ipv6_method'], `${label}.ipv6_method`),
        ipv6Addresses: decodeApiContractArray(record['ipv6_addresses'], `${label}.ipv6_addresses`, readRequiredStringValue),
        ipv6Gateway: readRequiredStringValue(record['ipv6_gateway'], `${label}.ipv6_gateway`),
        ipv6Dns: decodeApiContractArray(record['ipv6_dns'], `${label}.ipv6_dns`, readRequiredStringValue)
    };
};
const decodeOsNetworkStatus = (value: ApiResponsePayload): OsNetworkStatusResponse => {
    const record = requireRecord(value, 'OS network status');
    return {
        timestampMs: readRequiredFiniteNumberValue(record['timestamp_ms'], 'OS network status.timestamp_ms'),
        devices: decodeApiContractArray(record['devices'], 'OS network status.devices', requireRecord).map((entry, index) => decodeDevice(entry, `OS network status.devices[${String(index)}]`)),
        connections: decodeApiContractArray(record['connections'], 'OS network status.connections', requireRecord).map((entry, index) => decodeConnection(entry, `OS network status.connections[${String(index)}]`))
    };
};
const decodeOsNetworkConnections = (value: ApiResponsePayload): OsNetworkConnectionsResponse => {
    const record = requireRecord(value, 'OS network connections');
    return { connections: decodeApiContractArray(record['connections'], 'OS network connections.connections', requireRecord).map((entry, index) => decodeConnection(entry, `OS network connections.connections[${String(index)}]`)) };
};
const decodeOsNetworkDevices = (value: ApiResponsePayload): OsNetworkDevicesResponse => {
    const record = requireRecord(value, 'OS network devices');
    return { devices: decodeApiContractArray(record['devices'], 'OS network devices.devices', requireRecord).map((entry, index) => decodeDevice(entry, `OS network devices.devices[${String(index)}]`)) };
};
const decodeOsNetworkProfile = (value: ApiResponsePayload): OsNetworkProfileResponse => {
    const record = requireRecord(value, 'OS network profile');
    return { profile: decodeProfile(record['profile'], 'OS network profile.profile') };
};

export { decodeOsNetworkConnections, decodeOsNetworkDevices, decodeOsNetworkProfile, decodeOsNetworkStatus };
export type { OsNetworkConnection, OsNetworkConnectionProfile, OsNetworkConnectionsResponse, OsNetworkDevice, OsNetworkDevicesResponse, OsNetworkProfileResponse, OsNetworkStatusResponse };
