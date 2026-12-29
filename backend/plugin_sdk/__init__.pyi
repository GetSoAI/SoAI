"""SoAI - Plugin SDK public typing surface [backend/plugin_sdk/__init__.pyi]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.archives.errors import ArchiveLinkTargetNotFoundError
from core.concurrency.cancellation import CancellationToken
from core.concurrency.cancellation_cleanup import (
    cancellation_cleanup,
    run_idempotent_current_task_operation,
)
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.gpu_binding import gpu_binding_selected_device_ids
from core.config.protocols import ConfigProtocol
from core.errors.backend_lifecycle import (
    BackendRebootRequired,
    IpcCancellationCleanupError,
    NativeProbeTerminationError,
)
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.memory_exhaustion import (
    classify_memory_exhaustion,
    raise_for_memory_exhaustion,
)
from core.errors.public_projection import project_public_error
from core.events.protocols import EventBusProtocol
from core.files.file_identity import FileIdentity
from core.files.inline_image_payload import estimate_inline_image_base64_chars
from core.files.locking import guarded_file_lock
from core.files.temp_files import create_persistent_staging_directory
from core.files.windows_reparse_points import is_windows_reparse_point
from core.filesystem.async_queries import (
    async_isdir,
    async_isfile,
    async_islink,
    async_listdir,
    async_makedirs,
    async_path_exists,
)
from core.filesystem.hashing import (
    calculate_directory_hash,
    calculate_file_hash,
    calculate_file_hash_sync,
)
from core.filesystem.install_tree_sync import fsync_install_tree
from core.filesystem.open_files import open_regular_binary_no_symlink
from core.filesystem.operation_errors import (
    build_filesystem_operation_error,
    raise_for_exhausted_storage,
)
from core.filesystem.size_calculation import get_path_size
from core.hardware.disk_reservation_records import DiskSpaceReservationRequest
from core.hardware.gpu_inventory_errors import require_gpu_discovery_capabilities
from core.hardware.native_compatibility import (
    require_cpu_instruction_features,
    require_cuda_13_device_support,
)
from core.hardware.native_compatibility_assessment import (
    NativeCompatibilityAssessment,
    assess_native_compatibility,
    has_native_runtime_evidence,
    require_native_compatibility,
    resolve_cuda_device_uuids,
    resolve_xpu_device_uuids,
)
from core.hardware.native_execution_devices import native_execution_devices_unchanged
from core.ipc.settings import resolve_ipc_max_message_bytes_from_env
from core.media.image_capability_inspection import build_local_image_capability_inspection
from core.media.image_contracts import (
    ImageDimensionGrid,
    ImageEditIntent,
    ImageFixedSizes,
    ImageGenerationIntent,
    ImageGeometry,
    ImageInputReference,
    ImageMaskConstraint,
    ImageModelDescriptor,
    ImageOperationDescriptor,
    ImageOutputConstraint,
    ImagePromptConstraint,
    ImageReferenceConstraint,
    ImageSourcePreparation,
    ImageTokenizerBudget,
    ImageUpscaleConstraint,
    ImageUpscaleIntent,
)
from core.media.image_descriptor_decoding import decode_image_model_descriptor
from core.media.image_descriptor_encoding import encode_image_model_descriptor
from core.media.image_execution_binding import image_descriptor_fingerprint
from core.media.image_geometry import encode_image_size_constraint
from core.media.image_local_execution import LocalImageExecutionDeclaration
from core.media.image_outcome_fields import encode_image_failure
from core.media.image_request_codec import decode_image_request, encode_image_request
from core.media.image_request_errors import build_image_request_validation_error
from core.media.image_result_codec import decode_image_runtime_result, encode_image_runtime_result
from core.media.image_runtime_result import (
    ImageBlockedOutput,
    ImageExecutionProvenance,
    ImageFailedOutput,
    ImageProducedOutput,
    ImageRuntimeResult,
)
from core.media.image_source_constraints import (
    encode_image_source_preparation,
    preserved_image_source_preparation,
)
from core.media.process_runtime import resolve_managed_media_executables
from core.models.artifact_observation import (
    capture_model_artifact_observation,
    index_model_artifact_records,
    model_artifact_observation_metadata,
    model_discovery_artifact_id,
    read_cached_model_artifact,
)
from core.models.capability_inspection import (
    build_model_capability_inspection,
    degrade_provider_model_capability_inspections,
    model_capability_inspection_fingerprint,
    read_cached_model_capability_inspection,
)
from core.models.context_window import extract_context_window_tokens_from_metadata
from core.models.discovery_context import ModelDiscoveryContext
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.models.execution_declarations import validate_model_execution_declarations
from core.models.gguf_capability_metadata import GgufModelMetadata, read_gguf_metadata
from core.models.image_parameter_profile import (
    ImageParameterProfile,
    resolve_image_parameter_profile,
)
from core.models.image_request_parameters import (
    project_image_role_parameters,
    validate_image_operation_parameters,
)
from core.models.metadata_json import ModelMetadataJSON, read_model_metadata_json
from core.models.provider_backing import select_provider_model_records
from core.models.provider_catalog_observation import (
    provider_catalog_conditional_headers as provider_catalog_conditional_headers,
)
from core.models.provider_catalog_observation import (
    read_provider_catalog_validators as read_provider_catalog_validators,
)
from core.models.remote_model_search_payloads import normalize_model_search_payload
from core.models.verified_artifact import ModelChecksumEvidence, verify_model_artifact_file
from core.network.errors import HTTPReadUnavailableError
from core.network.retryable_reads import run_retryable_http_read
from core.openai.audio_upload_responses import (
    AUDIO_UPLOAD_ERROR_RESPONSE_MARKER,
    build_audio_upload_error_response,
    is_audio_upload_error_response,
    read_audio_upload_error_response,
)
from core.openai.capability_evidence import (
    build_openai_model_capability_profile,
    build_openai_model_unknown_defaults,
)
from core.openai.capability_evidence_contract import (
    extract_openai_model_capability_facts as extract_openai_model_capability_facts,
)
from core.openai.context_overflow_validation import (
    build_context_overflow_validation_error,
    extract_context_overflow_validation,
)
from core.openai.embedding import (
    merge_embedding_batch_responses,
    prepare_embedding_batches,
    resolve_embedding_batch_limit,
)
from core.openai.endpoint_request_contracts import OpenAIRequestBodyOperation
from core.openai.model_output_contract_errors import (
    build_invalid_tool_call_json_error_details,
    is_invalid_tool_call_json_contract_error,
)
from core.openai.provider_http_errors import build_openai_provider_http_error
from core.openai.provider_transport import (
    build_openai_provider_headers,
    build_openai_upstream_error_details,
    compose_openai_provider_url,
    normalize_openai_provider_query_params,
)
from core.plugins.backend_variants import (
    AUTO_BACKEND_VARIANT_ID,
    build_auto_backend_variant_option,
    normalize_backend_variant_id,
    require_backend_variant_id,
    resolve_cuda_backend_availability,
)
from core.plugins.logo_contract import (
    LOGO_FILENAMES,
    MAX_LOGO_DIMENSION,
    MAX_LOGO_OUTPUT_BYTES,
    MAX_LOGO_SOURCE_BYTES,
    PluginLogoResult,
    PluginLogoSource,
)
from core.plugins.logo_images import sanitize_plugin_logo
from core.plugins.protocols_instance import FilesProtocol
from core.plugins.protocols_runtime import (
    PluginHardwareRuntimeProtocol,
    PluginStorageReservationLeaseProtocol,
    PluginStorageRuntimeProtocol,
    PluginStorageWriteClaimProtocol,
)
from core.plugins.runtime_services import (
    PLUGIN_MODULE_PREFIX,
    UNLOAD_ALL_MODELS_SENTINEL,
    PluginPathResolver,
    PluginRuntimeServices,
)
from core.plugins.windows_guest_layout import (
    require_windows_guest_model_storage,
    windows_guest_command,
    windows_guest_directory,
    windows_guest_ownership,
    windows_guest_retirement_pending,
)
from core.security.public_text_redaction import sanitize_public_diagnostic_text
from core.serialization.base64_values import decode_base64_ascii
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_value
from core.streaming.bounded_stream import bounded_byte_stream
from core.studio.image_attempt_authority import ImageAttemptAuthority
from core.studio.image_non_execution import ImageNonExecutionProof
from core.system.async_process_capture import run_argv_capture_async
from core.system.commands import run_argv_capture
from core.system.docker_storage.location import DockerStorageLocation
from core.system.docker_storage.resolver import resolve_docker_storage, revalidate_docker_storage
from core.system.native_image_budget import NativeImageAllowance, native_image_allowance
from core.system.native_runtime_probes import (
    NativeProbeBudget,
    RuntimeVerificationFailedError,
    RuntimeVerificationTimeoutError,
    capture_native_probe,
    interpreter_probe_budget,
    run_native_probe,
    runtime_probe_failure_error,
    runtime_timeout_error,
)
from core.system.subprocess_env import build_minimal_subprocess_env
from core.tasks.periodic import run_periodic_task
from core.types.dict import freeze_json_dict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.types.json_value import filter_json_mapping_strict
from core.types.protocols import HttpClientProtocol
from plugin_sdk.config import Config, ConfigError
from plugin_sdk.config_building import build_config, safe_config_float, safe_config_int
from plugin_sdk.contracts.accelerator_environment import build_accelerator_environment
from plugin_sdk.contracts.accelerator_inventory import snapshot_accelerator_inventory
from plugin_sdk.contracts.archive_extraction import (
    async_safe_tar_extractall,
    async_safe_zip_extractall,
)
from plugin_sdk.contracts.artifact_directory import (
    collect_artifact_directories,
    walk_artifact_directory,
)
from plugin_sdk.contracts.backend_variant_resources import load_backend_variant_options
from plugin_sdk.contracts.chat_template_role_policy import (
    SOAI_CHAT_TEMPLATE_MAX_ROLE_PARAMETER,
    normalize_openai_messages_for_chat_template_role_policy,
    normalize_openai_responses_input_for_chat_template_role_policy,
    prepare_openai_request_for_chat_template_role_policy,
    strip_soai_internal_chat_template_parameters,
)
from plugin_sdk.contracts.config_access import (
    get_config_bool,
    get_config_float,
    get_config_int,
    get_config_str,
)
from plugin_sdk.contracts.downloads import DownloadInterruption, async_stream_download_to_file
from plugin_sdk.contracts.errors import (
    ErrorType,
    PluginConfigurationError,
    error_type_to_status_code,
)
from plugin_sdk.contracts.local_artifact_removal import delete_local_model_artifact
from plugin_sdk.contracts.loopback_listener_processes import (
    LoopbackListenerIdentity,
    LoopbackListenerResolution,
    reconcile_managed_script_processes,
    resolve_verified_loopback_listener_identity,
    terminate_verified_loopback_listener,
)
from plugin_sdk.contracts.metadata import ModelMetadataStore, read_metadata
from plugin_sdk.contracts.model_artifacts import (
    LocalArtifact,
    RemoteArtifact,
    RemoteArtifactFile,
    build_artifact_directory_name,
    build_direct_artifact_directory,
    group_remote_artifact_files,
    inspect_artifact_directory,
    parse_artifact_shard_filename,
    select_artifact_reference,
)
from plugin_sdk.contracts.model_variants import build_model_variant, normalize_variant_name
from plugin_sdk.contracts.native_runtime_probe import (
    NativeRuntimeProbeResult,
    classify_llama_server_probe,
    run_native_runtime_probe,
)
from plugin_sdk.contracts.openai import (
    OPENAI_CAPABILITY_CATEGORIES,
    OPENAI_FEATURE_MATRIX,
    ExternalProviderMode,
    OpenAIChatFeature,
    OpenAIEndpoint,
    OpenAIImageFeature,
    OpenAIModality,
    normalize_external_provider_mode,
    normalize_openai_modalities,
    normalize_openai_modalities_strict,
    normalize_openai_modality,
)
from plugin_sdk.contracts.openai_request_payloads import (
    build_openai_upstream_request_body_payload,
    resolve_openai_upstream_custom_request_field_names,
)
from plugin_sdk.contracts.outbound_headers import (
    build_artifact_download_headers,
    build_github_api_headers,
    build_model_registry_headers,
    build_outbound_request_headers,
    merge_outbound_headers,
)
from plugin_sdk.contracts.parameters import (
    ClonableField,
    NoDefault,
    ParameterDefinition,
    build_parameter_schema,
)
from plugin_sdk.contracts.process_diagnostics import (
    read_recent_process_log,
    wait_for_process_output_drained,
)
from plugin_sdk.contracts.process_lifecycle import check_process_alive
from plugin_sdk.contracts.process_sessions import (
    ManagedProcessSession,
    spawn_logged_process,
    terminate_logged_process,
)
from plugin_sdk.contracts.progress import (
    DownloadProgressReporter,
    DownloadStatsPayload,
    ProgressPayload,
    SpeedCalculator,
    format_progress_bar,
    get_progress_payload,
)
from plugin_sdk.contracts.prompt_token_counting import (
    build_estimated_prompt_token_count_result,
    build_exact_prompt_token_count_result,
    build_unsupported_prompt_token_count_result,
)
from plugin_sdk.contracts.quantization_tokens import extract_quantization_token
from plugin_sdk.contracts.repository_artifacts import (
    build_repository_artifact_directory,
    build_repository_artifact_model_identifier,
    resolve_repository_artifact_model_identifier,
)
from plugin_sdk.contracts.reserved_writes import (
    write_metadata_with_disk_reservation,
    write_text_with_disk_reservation,
    write_text_with_disk_reservation_sync,
)
from plugin_sdk.contracts.safe_paths import (
    resolve_plugin_backend_root,
    safe_join_under_base,
)
from plugin_sdk.contracts.schema_cli_arguments import build_schema_cli_arguments
from plugin_sdk.contracts.server_observation import (
    ServerObservation,
    ServerObservationDependencies,
)
from plugin_sdk.contracts.tar_zst_extraction import async_safe_tar_zst_extractall
from plugin_sdk.contracts.transfer import (
    calculate_eta,
    format_eta,
    format_speed,
    format_transfer_details,
    format_transfer_log_suffix,
    format_transfer_size,
    format_transfer_status_message,
)
from plugin_sdk.contracts.version import get_core_version
from plugin_sdk.errors import (
    AcceleratorMemoryExhaustedError,
    BackendPrerequisiteError,
    ConfigurationError,
    ExternalServiceError,
    FeatureDisabledError,
    ModelOutputContractError,
    NotFoundError,
    PayloadTooLargeError,
    ProcessError,
    SecurityError,
    SoAIError,
    StateError,
    SystemMemoryExhaustedError,
    ValidationError,
)
from plugin_sdk.events import ProviderStatusUpdatedEvent
from plugin_sdk.filesystem.directory_creation import (
    ensure_dirs_exist,
    ensure_parent_dirs_exist,
)
from plugin_sdk.filesystem.files import Files
from plugin_sdk.filesystem.removal import async_remove
from plugin_sdk.hf.normalize import normalize_hf_model_input
from plugin_sdk.hf.search import (
    RemoteModelSearchError,
    RemoteModelSearchResult,
    RemoteModelSearchVariant,
    build_model_search_terms,
    hf_model_search,
    resolve_hf_token,
)
from plugin_sdk.protocols import AcceleratorInventoryProviderProtocol
from plugin_sdk.public_exports_type_stubs import (
    BasePlugin,
    enforce_offline_policy,
    require_online_mode,
)
from plugin_sdk.runtime import (
    ModelContext,
    RequestContext,
    Shutdownable,
    create_system_context,
    get_runtime_platform,
    runtime_flags,
)
from plugin_sdk.runtime_network import (
    OfflineModeError,
    create_guarded_async_http_client,
    guard_outbound_http_request,
    is_block_private_network_egress_enabled,
    is_loopback_host,
    is_offline_mode_enabled,
    validate_local_only_url,
    validate_runtime_host_port,
)

__all__: tuple[str, ...] = (
    "ImageInputReference",
    "ImageGenerationIntent",
    "ImageEditIntent",
    "ImageUpscaleIntent",
    "decode_image_request",
    "encode_image_request",
    "ImageExecutionProvenance",
    "ImageProducedOutput",
    "ImageBlockedOutput",
    "ImageFailedOutput",
    "ImageRuntimeResult",
    "decode_image_runtime_result",
    "encode_image_runtime_result",
    "ImageGeometry",
    "ImageFixedSizes",
    "ImageDimensionGrid",
    "ImageSourcePreparation",
    "ImageReferenceConstraint",
    "ImageMaskConstraint",
    "ImageTokenizerBudget",
    "ImagePromptConstraint",
    "ImageOutputConstraint",
    "ImageUpscaleConstraint",
    "ImageOperationDescriptor",
    "ImageModelDescriptor",
    "ImageAttemptAuthority",
    "ImageNonExecutionProof",
    "LocalImageExecutionDeclaration",
    "image_descriptor_fingerprint",
    "encode_image_size_constraint",
    "encode_image_source_preparation",
    "preserved_image_source_preparation",
    "project_image_role_parameters",
    "validate_image_operation_parameters",
    "decode_base64_ascii",
    "bounded_byte_stream",
    "estimate_inline_image_base64_chars",
    "resolve_ipc_max_message_bytes_from_env",
    "parse_json_value",
    "serialize_json_compact_stable",
    "decode_image_model_descriptor",
    "encode_image_model_descriptor",
    "ImageParameterProfile",
    "resolve_image_parameter_profile",
    "load_backend_variant_options",
    "LOGO_FILENAMES",
    "MAX_LOGO_SOURCE_BYTES",
    "MAX_LOGO_DIMENSION",
    "MAX_LOGO_OUTPUT_BYTES",
    "PluginLogoSource",
    "PluginLogoResult",
    "sanitize_plugin_logo",
    "AcceleratorMemoryExhaustedError",
    "BackendPrerequisiteError",
    "BackendRebootRequired",
    "ArchiveLinkTargetNotFoundError",
    "AUTO_BACKEND_VARIANT_ID",
    "BasePlugin",
    "ClonableField",
    "Config",
    "ConfigProtocol",
    "ConfigError",
    "create_guarded_async_http_client",
    "create_system_context",
    "DownloadProgressReporter",
    "DownloadStatsPayload",
    "coerce_to_soai_error",
    "log_exception",
    "log_handled_exception",
    "sanitize_public_diagnostic_text",
    "ProgressPayload",
    "SpeedCalculator",
    "format_progress_bar",
    "get_progress_payload",
    "ErrorType",
    "EventBusProtocol",
    "HttpClientProtocol",
    "check_process_alive",
    "Files",
    "FilesProtocol",
    "JSONDict",
    "JSONValue",
    "is_json_dict",
    "ModelContext",
    "ModelDiscoveryContext",
    "ModelChecksumEvidence",
    "verify_model_artifact_file",
    "capture_model_artifact_observation",
    "index_model_artifact_records",
    "model_discovery_artifact_id",
    "read_cached_model_artifact",
    "model_artifact_observation_metadata",
    "OfflineModeError",
    "ModelMetadataStore",
    "NoDefault",
    "ConfigurationError",
    "ExternalProviderMode",
    "ExternalServiceError",
    "OPENAI_CAPABILITY_CATEGORIES",
    "FeatureDisabledError",
    "OPENAI_FEATURE_MATRIX",
    "ModelOutputContractError",
    "OpenAIChatFeature",
    "NotFoundError",
    "PayloadTooLargeError",
    "OpenAIEndpoint",
    "ProcessError",
    "OpenAIImageFeature",
    "SecurityError",
    "OpenAIModality",
    "SoAIError",
    "normalize_external_provider_mode",
    "StateError",
    "ServerObservation",
    "ServerObservationDependencies",
    "SystemMemoryExhaustedError",
    "normalize_openai_modalities",
    "ValidationError",
    "normalize_openai_modalities_strict",
    "normalize_openai_modality",
    "OpenAIRequestBodyOperation",
    "AUDIO_UPLOAD_ERROR_RESPONSE_MARKER",
    "build_audio_upload_error_response",
    "is_audio_upload_error_response",
    "read_audio_upload_error_response",
    "build_openai_provider_headers",
    "build_exact_prompt_token_count_result",
    "build_estimated_prompt_token_count_result",
    "build_unsupported_prompt_token_count_result",
    "build_context_overflow_validation_error",
    "build_openai_upstream_error_details",
    "build_openai_provider_http_error",
    "build_openai_model_capability_profile",
    "build_openai_model_unknown_defaults",
    "read_model_metadata_json",
    "ModelMetadataJSON",
    "FileIdentity",
    "open_regular_binary_no_symlink",
    "GgufModelMetadata",
    "ModelDiscoverySnapshot",
    "select_provider_model_records",
    "provider_catalog_conditional_headers",
    "read_provider_catalog_validators",
    "build_model_capability_inspection",
    "build_local_image_capability_inspection",
    "validate_model_execution_declarations",
    "extract_openai_model_capability_facts",
    "degrade_provider_model_capability_inspections",
    "model_capability_inspection_fingerprint",
    "read_cached_model_capability_inspection",
    "read_gguf_metadata",
    "extract_context_window_tokens_from_metadata",
    "compose_openai_provider_url",
    "extract_context_overflow_validation",
    "normalize_openai_provider_query_params",
    "build_artifact_download_headers",
    "build_github_api_headers",
    "build_model_registry_headers",
    "build_outbound_request_headers",
    "merge_outbound_headers",
    "PLUGIN_MODULE_PREFIX",
    "ParameterDefinition",
    "PluginConfigurationError",
    "PluginPathResolver",
    "PluginHardwareRuntimeProtocol",
    "PluginRuntimeServices",
    "PluginStorageReservationLeaseProtocol",
    "PluginStorageRuntimeProtocol",
    "PluginStorageWriteClaimProtocol",
    "ProviderStatusUpdatedEvent",
    "RemoteModelSearchError",
    "RemoteModelSearchResult",
    "RemoteModelSearchVariant",
    "build_model_search_terms",
    "hf_model_search",
    "resolve_hf_token",
    "normalize_model_search_payload",
    "RequestContext",
    "Shutdownable",
    "UNLOAD_ALL_MODELS_SENTINEL",
    "build_invalid_tool_call_json_error_details",
    "is_invalid_tool_call_json_contract_error",
    "validate_local_only_url",
    "validate_runtime_host_port",
    "async_safe_tar_zst_extractall",
    "async_isdir",
    "async_isfile",
    "async_islink",
    "async_listdir",
    "async_makedirs",
    "async_path_exists",
    "async_remove",
    "async_safe_tar_extractall",
    "async_safe_zip_extractall",
    "DownloadInterruption",
    "async_stream_download_to_file",
    "run_retryable_http_read",
    "run_idempotent_current_task_operation",
    "run_joined_thread_call",
    "create_persistent_staging_directory",
    "HTTPReadUnavailableError",
    "build_config",
    "build_auto_backend_variant_option",
    "LocalArtifact",
    "RemoteArtifact",
    "RemoteArtifactFile",
    "build_artifact_directory_name",
    "build_direct_artifact_directory",
    "collect_artifact_directories",
    "delete_local_model_artifact",
    "walk_artifact_directory",
    "group_remote_artifact_files",
    "inspect_artifact_directory",
    "parse_artifact_shard_filename",
    "select_artifact_reference",
    "build_model_variant",
    "build_parameter_schema",
    "build_schema_cli_arguments",
    "build_accelerator_environment",
    "AcceleratorInventoryProviderProtocol",
    "snapshot_accelerator_inventory",
    "gpu_binding_selected_device_ids",
    "freeze_json_dict",
    "filter_json_mapping_strict",
    "require_cpu_instruction_features",
    "require_cuda_13_device_support",
    "NativeCompatibilityAssessment",
    "require_native_compatibility",
    "assess_native_compatibility",
    "has_native_runtime_evidence",
    "resolve_cuda_device_uuids",
    "resolve_xpu_device_uuids",
    "native_execution_devices_unchanged",
    "require_gpu_discovery_capabilities",
    "windows_guest_command",
    "windows_guest_directory",
    "windows_guest_ownership",
    "windows_guest_retirement_pending",
    "require_windows_guest_model_storage",
    "build_repository_artifact_directory",
    "build_repository_artifact_model_identifier",
    "resolve_repository_artifact_model_identifier",
    "calculate_directory_hash",
    "calculate_eta",
    "calculate_file_hash",
    "calculate_file_hash_sync",
    "fsync_install_tree",
    "enforce_offline_policy",
    "ensure_dirs_exist",
    "ensure_parent_dirs_exist",
    "error_type_to_status_code",
    "extract_quantization_token",
    "format_eta",
    "format_speed",
    "format_transfer_details",
    "format_transfer_log_suffix",
    "format_transfer_size",
    "format_transfer_status_message",
    "get_core_version",
    "get_runtime_platform",
    "get_path_size",
    "get_config_bool",
    "get_config_float",
    "get_config_int",
    "get_config_str",
    "guarded_file_lock",
    "guard_outbound_http_request",
    "is_block_private_network_egress_enabled",
    "is_loopback_host",
    "is_offline_mode_enabled",
    "merge_embedding_batch_responses",
    "normalize_hf_model_input",
    "normalize_backend_variant_id",
    "DiskSpaceReservationRequest",
    "resolve_cuda_backend_availability",
    "normalize_variant_name",
    "prepare_embedding_batches",
    "read_metadata",
    "read_recent_process_log",
    "wait_for_process_output_drained",
    "classify_memory_exhaustion",
    "raise_for_memory_exhaustion",
    "raise_for_exhausted_storage",
    "require_online_mode",
    "require_backend_variant_id",
    "resolve_embedding_batch_limit",
    "run_periodic_task",
    "run_argv_capture",
    "run_argv_capture_async",
    "NativeImageAllowance",
    "native_image_allowance",
    "RuntimeVerificationTimeoutError",
    "interpreter_probe_budget",
    "run_native_probe",
    "capture_native_probe",
    "runtime_timeout_error",
    "runtime_probe_failure_error",
    "RuntimeVerificationFailedError",
    "NativeProbeBudget",
    "DockerStorageLocation",
    "IpcCancellationCleanupError",
    "is_windows_reparse_point",
    "MonotonicDeadline",
    "deadline_after",
    "resolve_docker_storage",
    "revalidate_docker_storage",
    "build_minimal_subprocess_env",
    "resolve_managed_media_executables",
    "runtime_flags",
    "safe_config_float",
    "safe_config_int",
    "resolve_plugin_backend_root",
    "safe_join_under_base",
    "ManagedProcessSession",
    "LoopbackListenerIdentity",
    "LoopbackListenerResolution",
    "reconcile_managed_script_processes",
    "resolve_verified_loopback_listener_identity",
    "spawn_logged_process",
    "terminate_verified_loopback_listener",
    "terminate_logged_process",
    "write_metadata_with_disk_reservation",
    "write_text_with_disk_reservation",
    "write_text_with_disk_reservation_sync",
    "SOAI_CHAT_TEMPLATE_MAX_ROLE_PARAMETER",
    "normalize_openai_messages_for_chat_template_role_policy",
    "normalize_openai_responses_input_for_chat_template_role_policy",
    "prepare_openai_request_for_chat_template_role_policy",
    "strip_soai_internal_chat_template_parameters",
    "build_openai_upstream_request_body_payload",
    "resolve_openai_upstream_custom_request_field_names",
    "NativeProbeTerminationError",
    "NativeRuntimeProbeResult",
    "run_native_runtime_probe",
    "classify_llama_server_probe",
    "build_filesystem_operation_error",
    "cancellation_cleanup",
    "CancellationToken",
    "project_public_error",
    "encode_image_failure",
    "build_image_request_validation_error",
)
