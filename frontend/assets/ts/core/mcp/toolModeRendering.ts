/* SoAI - Shared frontend MCP tool mode rendering [frontend/assets/ts/core/mcp/toolModeRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { applyMcpToolGroupToggle } from '@core/mcp/toolGroupToggle.ts';
import { filterMcpToolGroupTools } from '@core/mcp/toolSearchFilter.ts';
import { dom } from '@core/dom/dom.ts';
import { handleSegmentedControlEvent } from '@core/ui/controls/segmentedcontrol/interaction.ts';
import { renderSegmentedControl, segmentedOptions, syncSegmentedControl } from '@core/ui/controls/segmentedcontrol/view.ts';
import { i18n } from '@core/i18n/index.ts';
import type { McpConfig, McpTool, McpToolMode } from '@core/mcp/configTypes.ts';
import { syncMcpToolSearchSelection } from '@core/mcp/toolSearchSelection.ts';
import { renderToolGroups, type BuildToggleSwitch, type McpToolGroupRenderHost, type McpToolLockReasonResolver, type McpToolSelectionLockResolver } from '@core/mcp/toolGroupRendering.ts';
import { resolveMcpToolsForMode } from '@core/mcp/toolModeSelection.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

interface McpToolModeRenderHost extends McpToolGroupRenderHost {
    updateHTML(element: Element, html: string): void;
    toggleClassName(element: Element, className: string, add: boolean): void;
}

const MCP_TOOL_MODES: readonly McpToolMode[] = Object.freeze(['default', 'plan', 'execute']);

const resolveMcpToolModeLabel = (mode: McpToolMode): string => {
    switch (mode) {
        case 'default':
            return i18n.t('chat.agent.tools.tabDefault');
        case 'plan':
            return i18n.t('chat.agent.tools.tabPlan');
        case 'execute':
            return i18n.t('chat.agent.tools.tabExecute');
    }
};

const resolveModeToolSelection = (config: McpConfig<JsonValue | null>, mode: McpToolMode): Set<string> => {
    return new Set<string>(resolveMcpToolsForMode(config, mode));
};

const modeVariant = (mode: McpToolMode): 'neutral' | 'violet' | 'warning' => (mode === 'plan' ? 'violet' : mode === 'execute' ? 'warning' : 'neutral');

const syncModeSelection = (control: HTMLElement, selected: McpToolMode): void => {
    syncSegmentedControl(control, selected);
    for (const mode of MCP_TOOL_MODES) control.classList.toggle(`ui-variant-${modeVariant(mode)}`, mode === selected);
};

const selectMcpToolMode = (container: Element, selected: McpToolMode): void => {
    const control = dom.resolve('.mcp-tool-mode-tabs', container);
    const previous = dom.resolve('.mcp-tool-mode-panel--active', container);
    const next = dom.resolve(`.mcp-tool-mode-panel[data-tool-mode="${selected}"]`, container);
    if (!(control instanceof HTMLElement) || !previous || !next) throw new Error('MCP tool mode selector requires its panels');
    if (previous === next) return;

    const groups = new Map(dom.resolveAll('.mcp-tool-group', previous).map((group) => [group.getAttribute('data-server-id'), group]));
    const changes = dom.resolveAll('.mcp-tool-group', next).map((group) => {
        const source = groups.get(group.getAttribute('data-server-id'));
        const chevron = dom.resolve('.mcp-tool-group-chevron-button', group);
        if (!source || !chevron) throw new Error('MCP tool mode panels require matching server groups');
        const toggle = dom.resolve('.mcp-server-toggle', source)?.closest('.toggle-switch');
        return { group, chevron, toggle, expanded: source.classList.contains('is-expanded') };
    });
    for (const { group, chevron, toggle, expanded } of changes) {
        if (group.classList.contains('is-expanded') !== expanded) applyMcpToolGroupToggle(group);
        if (toggle) chevron.before(toggle);
    }
    for (const input of dom.resolveAll('.mcp-tool-search-input', previous)) {
        if (input instanceof HTMLInputElement && input.value) {
            input.value = '';
            filterMcpToolGroupTools(input);
        }
    }
    for (const panel of [previous, next]) {
        panel.classList.toggle('mcp-tool-mode-panel--active', panel === next);
        panel.classList.toggle('u-hidden', panel !== next);
    }
    syncModeSelection(control, selected);
};

const syncModeSelector = (wrapper: HTMLElement, modes: readonly McpToolMode[], selected: McpToolMode, action: string): void => {
    const current = dom.resolve('.mcp-tool-mode-tabs', wrapper);
    const options = modes.map((mode) => ({ value: mode, label: resolveMcpToolModeLabel(mode) }));
    if (current instanceof HTMLElement) {
        const buttons = segmentedOptions(current);
        if (buttons.length === modes.length && buttons.every((button, index) => button.dataset['segmentedValue'] === modes[index] && button.dataset.action === action && button.textContent === options[index]?.label)) {
            syncModeSelection(current, selected);
            return;
        }
    }
    const markup = renderSegmentedControl({ name: 'mcp-tool-mode', className: 'mcp-tool-mode-tabs', label: i18n.t('chat.agent.tools.tabHint'), role: 'tablist', action, options, selectedValue: selected, variant: modeVariant(selected) });
    const control = dom.createFragment(markup).firstElementChild;
    if (!(control instanceof HTMLElement)) throw new TypeError('Expected MCP tool mode selector');
    control.addEventListener('keydown', (event) => handleSegmentedControlEvent(event, control, action, (_value, button) => button.click()));
    if (current) current.replaceWith(control);
    else wrapper.prepend(control);
};

const renderMcpToolModeGroups = <TKnowledgeState extends JsonValue | null>(inputArguments: { host: McpToolModeRenderHost; container: Element; emptyState: Element; config: McpConfig<TKnowledgeState>; tools: readonly McpTool[]; activeToolTab: McpToolMode; toolModes?: readonly McpToolMode[] | undefined; toolModeAction: string; buildToggleSwitch: BuildToggleSwitch; applyServerToolAvailability(serverConfigs: Record<string, boolean>): void; toggleClassName?: string | undefined; toggleIdPrefix?: string | undefined; collapsedToolGroups?: boolean | undefined; toolGroupToggleAction?: string | undefined; toolGroupToggleIcon?: TrustedHtml | undefined; expandedToolGroupIds?: ReadonlySet<string> | undefined; showServerToggles?: boolean | undefined; toolSearchAction?: string | undefined; isSelectionLocked?: McpToolSelectionLockResolver<TKnowledgeState>; resolveLockReason?: McpToolLockReasonResolver<TKnowledgeState> }): void => {
    if (inputArguments.tools.length === 0) {
        inputArguments.host.updateHTML(inputArguments.container, '');
        inputArguments.host.updateText(inputArguments.emptyState, i18n.t('chat.configuration.mcp.noTools'));
        inputArguments.host.toggleClassName(inputArguments.emptyState, 'u-hidden', false);
        return;
    }
    inputArguments.host.toggleClassName(inputArguments.emptyState, 'u-hidden', true);
    const toolModes = inputArguments.toolModes ?? MCP_TOOL_MODES;
    const existing = dom.resolve('.mcp-tools-mode-layout', inputArguments.container);
    const wrapper = existing instanceof HTMLElement ? existing : inputArguments.host.createElement('div', { class: 'mcp-tools-mode-layout' });
    if (toolModes.length > 1) syncModeSelector(wrapper, toolModes, inputArguments.activeToolTab, inputArguments.toolModeAction);
    else wrapper.replaceChildren();
    const panels = inputArguments.host.createElement('div', { class: 'mcp-tool-mode-panels' });
    toolModes.forEach((mode) => {
        const panel = inputArguments.host.createElement('div', {
            class: `mcp-tool-mode-panel${mode === inputArguments.activeToolTab ? ' mcp-tool-mode-panel--active' : ''}${mode === inputArguments.activeToolTab ? '' : ' u-hidden'}`,
            'data-tool-mode': mode,
            role: 'tabpanel'
        });
        inputArguments.host.appendToElement(
            panel,
            renderToolGroups({
                host: inputArguments.host,
                mode,
                tools: inputArguments.tools,
                selectedTools: resolveModeToolSelection(inputArguments.config, mode),
                serverConfigs: inputArguments.config.serverConfigs,
                config: inputArguments.config,
                buildToggleSwitch: inputArguments.buildToggleSwitch,
                toggleClassName: inputArguments.toggleClassName ?? 'mcp-tool-toggle mcp-input',
                toggleIdPrefix: inputArguments.toggleIdPrefix ?? 'mcp-tool-toggle',
                collapsed: inputArguments.collapsedToolGroups === true,
                ...(inputArguments.collapsedToolGroups === true && inputArguments.toolGroupToggleAction ? { toggleAction: inputArguments.toolGroupToggleAction } : {}),
                ...(inputArguments.collapsedToolGroups === true && inputArguments.toolGroupToggleIcon ? { toggleIcon: inputArguments.toolGroupToggleIcon } : {}),
                ...(inputArguments.expandedToolGroupIds ? { expandedServerIds: inputArguments.expandedToolGroupIds } : {}),
                showServerToggle: inputArguments.showServerToggles === true && mode === inputArguments.activeToolTab,
                ...(inputArguments.toolSearchAction ? { toolSearchAction: inputArguments.toolSearchAction } : {}),
                ...(inputArguments.isSelectionLocked ? { isSelectionLocked: inputArguments.isSelectionLocked } : {}),
                ...(inputArguments.resolveLockReason ? { resolveLockReason: inputArguments.resolveLockReason } : {})
            })
        );
        inputArguments.host.appendToElement(panels, panel);
    });
    const previousPanels = dom.resolve('.mcp-tool-mode-panels', wrapper);
    if (previousPanels) previousPanels.replaceWith(panels);
    else inputArguments.host.appendToElement(wrapper, panels);
    if (!existing) inputArguments.host.appendToElement(inputArguments.container, wrapper);
    inputArguments.applyServerToolAvailability(inputArguments.config.serverConfigs);
    syncMcpToolSearchSelection(inputArguments.container, inputArguments.config.serverConfigs);
};

export { MCP_TOOL_MODES, renderMcpToolModeGroups, resolveMcpToolModeLabel, resolveModeToolSelection, selectMcpToolMode };
export type { McpToolModeRenderHost };
