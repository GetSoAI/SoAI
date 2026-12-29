"""SoAI - Database tasks repository with query and lifecycle operations [backend/database/repositories/tasks/service.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from cryptography.fernet import Fernet

from core.database.task_requests import UnifiedTaskQueryRequest
from core.mutations.storage_composition import MutationStorageComposition
from database.repositories.tasks import queries
from database.repositories.tasks.conversion_recovery import (
    query_conversion_staging_tasks,
    query_unsettled_conversion_tools,
    record_conversion_recovery,
    record_conversion_staging_retired,
)
from database.repositories.tasks.durable_acceptance_policy import (
    DurableAcceptancePolicy,
    build_durable_acceptance_policy,
    rebuild_durable_acceptance_policy,
)
from database.repositories.tasks.image_artifact_availability import (
    record_studio_artifact_observations,
)
from database.repositories.tasks.image_asset_ownership import (
    image_input_assets_are_adopted,
    private_image_receipts_are_adopted,
)
from database.repositories.tasks.image_execution_transitions import (
    begin_image_attempt,
    begin_image_execution,
    confirm_image_non_execution,
)
from database.repositories.tasks.image_output_staging import (
    complete_image_output_staging,
    stage_image_output,
)
from database.repositories.tasks.image_publication import (
    begin_image_publication,
    record_image_publication,
)
from database.repositories.tasks.image_terminal_settlement import (
    query_unsettled_terminal_image_task_ids,
    record_image_terminal_settlement,
)
from database.repositories.tasks.lifecycle import (
    update_cancellation_requested_at_ms,
    update_cancellation_requested_at_ms_for_cancellation_id,
    update_orchestration_state,
)
from database.repositories.tasks.service_active_queries import (
    count_running_orchestrated_inference_tasks_for_owner,
    query_active_cancellation_ids,
    query_active_tasks_by_type,
    query_active_tasks_for_cancellation_id,
    query_stuck_active_tasks,
)
from database.repositories.tasks.service_conversation_interactions import (
    claim_interaction_secret,
    consume_interaction_secret_after_tool_checkpoint,
    consume_interaction_secrets_after_turn_checkpoint,
    has_interaction_checkpoint,
    mark_interaction_secret_downstream_started,
)
from database.repositories.tasks.service_lifecycle import (
    cleanup_expired_unified_tasks,
    create_unified_task,
    delete_unified_task,
    finalize_unified_task,
    reconcile_terminal_background_responses,
    update_unified_task_status,
)
from database.repositories.tasks.service_mutation_admission import (
    accept_mutation_task,
    advance_mutation_execution,
    claim_mutation,
    claim_next_mutation,
    get_plugin_install_suspension,
    get_suspended_backend_install,
    has_unsettled_backend_update,
    mark_backend_install_recovery_required,
    mutation_requires_fenced_finalization,
    quarantine_exhausted_mutations,
    query_expired_mutation_recovery_candidates,
    query_recovery_required_admissions,
    query_suspended_backend_installs,
    release_backend_update_recovery,
    release_mutation_recovery,
    renew_mutation_claim,
    reserve_backend_update_child,
    suspend_backend_install,
    validate_mutation_claim,
    wake_backend_install,
)
from database.repositories.tasks.service_orchestrator_queue import (
    accept_durable_inference_task,
    accept_local_image_inference,
    claim_orchestrator_queue_items,
    finalize_orchestrator_queue_item,
    get_unified_tasks_by_ids,
    is_orchestrator_queue_item_ready,
    mark_orchestrator_queue_item_prefetched_if_leased,
    mark_orchestrator_queue_item_running_if_leased,
    query_prefetched_orchestrated_task_ids,
    recover_expired_orchestrator_queue_items,
    release_orchestrator_queue_item_lease,
    requeue_orchestrated_inference_task,
    reserve_orchestrator_queue_scheduling_time,
)
from database.repositories.tasks.studio_account_cleanup import (
    can_reclaim_deleted_studio_original,
    continue_deleted_account_studio_cleanup,
    enqueue_orphaned_studio_cleanup,
    list_deleted_account_studio_tasks,
    purge_deleted_account_studio_task,
)
from database.repositories.tasks.studio_admission import (
    accept_studio_inference_task,
    lookup_studio_submission,
)
from database.repositories.tasks.studio_comparison import read_owned_studio_original
from database.repositories.tasks.studio_conversation_sources import infer_studio_conversation_source
from database.repositories.tasks.studio_follow_ups import settle_studio_follow_up
from database.repositories.tasks.studio_output_advance import advance_studio_output
from database.repositories.tasks.studio_output_page import (
    read_owned_studio_outputs,
    read_studio_verification_page,
)
from database.repositories.tasks.studio_output_records import (
    read_owned_studio_artifact,
    read_studio_follow_up_source,
)
from database.repositories.tasks.studio_provenance import resolve_studio_recipe_provenance
from database.repositories.tasks.studio_reads import (
    list_owned_studio,
    read_owned_studio,
    read_studio_verification_detail,
    require_studio_catalog_access,
)
from database.repositories.tasks.studio_search import search_owned_studio
from database.repositories.tasks.studio_titles import (
    edit_owned_studio_titles,
    rename_owned_studio,
)
from database.repositories.tasks.studio_tool_follow_ups import (
    cancel_studio_tool_follow_up,
    read_studio_tool_follow_up,
)
from database.repositories.tasks.translation_admission import (
    accept_translation,
    lookup_translation_submission,
    read_owned_translation,
)
from database.repositories.tasks.translation_checkpoints import write_translation_checkpoint
from database.repositories.tasks.translation_queue_replay import reject_invalid_translation_records
from database.repositories.tasks.translation_workspace import (
    read_translation_workspace,
    save_translation_workspace,
)

if TYPE_CHECKING:
    from core.config.protocols import ConfigProtocol
    from core.database.protocols import DatabaseCoreProtocol
    from core.events.protocols import EventBusProtocol
    from core.types.json import JSONDict
    from database.repositories.dependencies import DatabaseRepositoryDependencies

__all__ = ("DatabaseTasks",)


class DatabaseTasks:
    advance_studio_output = advance_studio_output
    can_reclaim_deleted_studio_original = can_reclaim_deleted_studio_original
    read_owned_studio_original = read_owned_studio_original
    read_owned_studio_artifact = read_owned_studio_artifact
    read_owned_studio_outputs = read_owned_studio_outputs
    read_studio_verification_page = read_studio_verification_page
    read_studio_follow_up_source = read_studio_follow_up_source
    settle_studio_follow_up = settle_studio_follow_up
    read_studio_tool_follow_up = read_studio_tool_follow_up
    cancel_studio_tool_follow_up = cancel_studio_tool_follow_up
    record_studio_artifact_observations = record_studio_artifact_observations
    enqueue_orphaned_studio_cleanup = enqueue_orphaned_studio_cleanup
    continue_deleted_account_studio_cleanup = continue_deleted_account_studio_cleanup
    list_deleted_account_studio_tasks = list_deleted_account_studio_tasks
    purge_deleted_account_studio_task = purge_deleted_account_studio_task
    resolve_studio_recipe_provenance = resolve_studio_recipe_provenance
    infer_studio_conversation_source = infer_studio_conversation_source
    read_owned_studio = read_owned_studio
    read_studio_verification_detail = read_studio_verification_detail
    list_owned_studio = list_owned_studio
    search_owned_studio = search_owned_studio
    rename_owned_studio = rename_owned_studio
    edit_owned_studio_titles = edit_owned_studio_titles
    require_studio_catalog_access = require_studio_catalog_access

    def __init__(self, deps: DatabaseRepositoryDependencies) -> None:
        self._config = deps.config
        self._event_bus = deps.event_bus
        self._core = deps.core
        self._fernets = deps.fernet
        self._application_base_path = deps.config.require_str("SYSTEM.PATHS.BASE")
        self._durable_acceptance_policy = build_durable_acceptance_policy(
            deps.config,
            database_path=self._core.writer.db_path,
            storage_manager=deps.storage_manager,
        )
        self._mutation_storage = deps.mutation_storage

    def replace_durable_acceptance_policy(self, config_dict: JSONDict) -> None:
        self._durable_acceptance_policy = rebuild_durable_acceptance_policy(
            config_dict,
            application_base_path=self._application_base_path,
            filesystem_path=self._durable_acceptance_policy.filesystem_path,
            storage_manager=self._durable_acceptance_policy.storage_manager,
        )

    @property
    def config(self) -> ConfigProtocol:
        return self._config

    @property
    def event_bus(self) -> EventBusProtocol | None:
        return self._event_bus

    @property
    def durable_acceptance_policy(self) -> DurableAcceptancePolicy:
        return self._durable_acceptance_policy

    @property
    def core(self) -> DatabaseCoreProtocol:
        return self._core

    @property
    def fernets(self) -> tuple[Fernet, ...]:
        return self._fernets

    @property
    def mutation_storage(self) -> MutationStorageComposition | None:
        return self._mutation_storage

    is_orchestrator_queue_item_ready = is_orchestrator_queue_item_ready

    async def get_unified_task(self, task_id: str) -> JSONDict | None:
        return await self._core.reader.execute_read(queries.get_unified_task_query, task_id)

    get_unified_tasks_by_ids = get_unified_tasks_by_ids

    async def query_unified_tasks(self, request: UnifiedTaskQueryRequest) -> list[JSONDict]:
        return await self._core.reader.execute_read(queries.query_unified_tasks_query, request)

    create_unified_task = create_unified_task
    begin_image_execution = begin_image_execution
    begin_image_attempt = begin_image_attempt
    confirm_image_non_execution = confirm_image_non_execution
    stage_image_output = stage_image_output
    begin_image_publication = begin_image_publication
    record_image_publication = record_image_publication
    complete_image_output_staging = complete_image_output_staging

    has_conversation_interaction_checkpoint = has_interaction_checkpoint
    claim_interaction_secret = claim_interaction_secret
    mark_interaction_secret_downstream_started = mark_interaction_secret_downstream_started
    consume_interaction_secret_after_tool_checkpoint = (
        consume_interaction_secret_after_tool_checkpoint
    )
    consume_interaction_secrets_after_turn_checkpoint = (
        consume_interaction_secrets_after_turn_checkpoint
    )

    accept_durable_inference_task = accept_durable_inference_task
    accept_local_image_inference = accept_local_image_inference

    lookup_translation_submission = lookup_translation_submission
    accept_translation = accept_translation
    read_owned_translation = read_owned_translation
    read_translation_workspace = read_translation_workspace
    save_translation_workspace = save_translation_workspace
    write_translation_checkpoint = write_translation_checkpoint
    reject_invalid_translation_records = reject_invalid_translation_records

    lookup_studio_submission = lookup_studio_submission

    image_input_assets_are_adopted = image_input_assets_are_adopted
    private_image_receipts_are_adopted = private_image_receipts_are_adopted

    accept_studio_inference_task = accept_studio_inference_task

    reserve_orchestrator_queue_scheduling_time = reserve_orchestrator_queue_scheduling_time

    record_image_terminal_settlement = record_image_terminal_settlement
    query_unsettled_terminal_image_task_ids = query_unsettled_terminal_image_task_ids
    update_unified_task_status = update_unified_task_status
    finalize_unified_task = finalize_unified_task
    reconcile_terminal_background_responses = reconcile_terminal_background_responses
    delete_unified_task = delete_unified_task
    query_conversion_staging_tasks = query_conversion_staging_tasks
    query_unsettled_conversion_tools = query_unsettled_conversion_tools
    record_conversion_recovery = record_conversion_recovery
    record_conversion_staging_retired = record_conversion_staging_retired
    cleanup_expired_unified_tasks = cleanup_expired_unified_tasks

    query_stuck_active_tasks = query_stuck_active_tasks

    update_orchestration_state = update_orchestration_state
    update_cancellation_requested_at_ms = update_cancellation_requested_at_ms
    update_cancellation_requested_at_ms_for_cancellation_id = (
        update_cancellation_requested_at_ms_for_cancellation_id
    )

    claim_orchestrator_queue_items = claim_orchestrator_queue_items
    recover_expired_orchestrator_queue_items = recover_expired_orchestrator_queue_items
    release_orchestrator_queue_item_lease = release_orchestrator_queue_item_lease
    mark_orchestrator_queue_item_running_if_leased = mark_orchestrator_queue_item_running_if_leased
    mark_orchestrator_queue_item_prefetched_if_leased = (
        mark_orchestrator_queue_item_prefetched_if_leased
    )
    finalize_orchestrator_queue_item = finalize_orchestrator_queue_item
    requeue_orchestrated_inference_task = requeue_orchestrated_inference_task
    query_prefetched_orchestrated_task_ids = query_prefetched_orchestrated_task_ids

    query_active_tasks_for_cancellation_id = query_active_tasks_for_cancellation_id
    query_active_tasks_by_type = query_active_tasks_by_type
    count_running_orchestrated_inference_tasks_for_owner = (
        count_running_orchestrated_inference_tasks_for_owner
    )
    query_active_cancellation_ids = query_active_cancellation_ids

    accept_mutation_task = accept_mutation_task
    advance_mutation_execution = advance_mutation_execution
    claim_mutation = claim_mutation
    claim_next_mutation = claim_next_mutation
    mutation_requires_fenced_finalization = mutation_requires_fenced_finalization
    quarantine_exhausted_mutations = quarantine_exhausted_mutations
    query_expired_mutation_recovery_candidates = query_expired_mutation_recovery_candidates
    query_recovery_required_admissions = query_recovery_required_admissions
    release_mutation_recovery = release_mutation_recovery
    release_backend_update_recovery = release_backend_update_recovery
    has_unsettled_backend_update = has_unsettled_backend_update
    reserve_backend_update_child = reserve_backend_update_child
    renew_mutation_claim = renew_mutation_claim
    validate_mutation_claim = validate_mutation_claim
    suspend_backend_install = suspend_backend_install
    mark_backend_install_recovery_required = mark_backend_install_recovery_required
    wake_backend_install = wake_backend_install
    get_suspended_backend_install = get_suspended_backend_install
    get_plugin_install_suspension = get_plugin_install_suspension
    query_suspended_backend_installs = query_suspended_backend_installs
