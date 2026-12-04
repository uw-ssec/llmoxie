"""Helper functions for creating Azure resources with LLMoxie configuration."""

import io
from pathlib import Path

import pulumi
import pulumi_azure_native as azure_native
from pulumi import Output
from ruamel.yaml import YAML

from ..config.schema import (
    CustomDomainConfig,
    IPSecurityRestrictionConfig,
    LiteLLMProxyConfig,
    LLMoxieConfig,
    container_app_environment,
)
from .container_apps import create_container_app_with_key_vault_secrets
from .redis import apply_redis_router_settings
from .traefik import (
    EDGE_PING_PATH,
    POLICY_DIGEST_ENV,
    TRAEFIK_CONFIG_DIR,
    TRAEFIK_DYNAMIC_SECRET,
    TRAEFIK_VOLUME_NAME,
    build_edge_static_args,
    build_traefik_container,
    build_traefik_volume,
    edge_policy_digest,
    policy_digest,
    policy_revision_suffix,
    render_dynamic_config,
    render_edge_dynamic_config,
)


def create_user_assigned_managed_identity(
    name: str,
    resource_group_name: Output[str],
    location: str,
    tags: dict[str, str] | None = None,
) -> azure_native.managedidentity.UserAssignedIdentity:
    """Create a user-assigned managed identity.

    Args:
        name: Managed identity name
        resource_group_name: Resource group name
        location: Azure region
        tags: Resource tags

    Returns:
        UserAssignedIdentity resource
    """
    identity = azure_native.managedidentity.UserAssignedIdentity(
        f"managed-identity-{name}",
        resource_name_=name,
        resource_group_name=resource_group_name,
        location=location,
        tags=tags,
    )

    return identity


def create_resource_group(
    name: str,
    location: str,
    tags: dict[str, str] | None = None,
) -> azure_native.resources.ResourceGroup:
    """Create an Azure Resource Group.

    Args:
        name: Resource group name
        location: Azure region
        tags: Resource tags

    Returns:
        ResourceGroup resource
    """
    return azure_native.resources.ResourceGroup(
        "resource-group",
        resource_group_name=name,
        location=location,
        tags=tags,
    )


def create_virtual_network(
    name: str,
    resource_group_name: Output[str],
    location: str,
    address_space: str,
    tags: dict[str, str] | None = None,
) -> azure_native.network.VirtualNetwork:
    """Create an Azure Virtual Network.

    Args:
        name: Virtual network name
        resource_group_name: Resource group name
        location: Azure region
        address_space: VNet address space (e.g., "10.0.0.0/16")
        tags: Resource tags

    Returns:
        VirtualNetwork resource
    """
    return azure_native.network.VirtualNetwork(
        "vnet",
        virtual_network_name=name,
        resource_group_name=resource_group_name,
        location=location,
        address_space=azure_native.network.AddressSpaceArgs(
            address_prefixes=[address_space],
        ),
        tags=tags,
    )


def create_log_analytics_workspace(
    name: str,
    resource_group_name: Output[str],
    location: str,
    retention_days: int = 90,
    daily_quota_gb: float | None = None,
    tags: dict[str, str] | None = None,
) -> azure_native.operationalinsights.Workspace:
    """Create a Log Analytics Workspace for monitoring.

    Args:
        name: Workspace name
        resource_group_name: Resource group name
        location: Azure region
        retention_days: Data retention in days
        daily_quota_gb: Daily ingestion cap in GB; None leaves ingestion uncapped
        tags: Resource tags

    Returns:
        Workspace resource
    """
    workspace_capping = (
        azure_native.operationalinsights.WorkspaceCappingArgs(
            daily_quota_gb=daily_quota_gb,
        )
        if daily_quota_gb is not None
        else None
    )
    return azure_native.operationalinsights.Workspace(
        "log-analytics",
        workspace_name=name,
        resource_group_name=resource_group_name,
        location=location,
        retention_in_days=retention_days,
        workspace_capping=workspace_capping,
        sku=azure_native.operationalinsights.WorkspaceSkuArgs(
            name="PerGB2018",
        ),
        tags=tags,
    )


def create_postgres_flexible_server(
    resource_group_name: Output[str],
    location: str,
    sku_name: str,
    storage_size_gb: int,
    postgresql_version: str,
    subnet_id: Output[str],
    high_availability: bool,
    backup_retention_days: int,
    geo_redundant_backup: bool,
    databases: list[str],
    key_vault: azure_native.keyvault.Vault,
    tags: dict[str, str] | None = None,
) -> azure_native.dbforpostgresql.Server:
    """Create a PostgreSQL Flexible Server with databases.

    This is a wrapper function that provides a simplified interface for the
    database creation functions from database.py module. It is not fully
    implemented and exists for API compatibility.

    Args:
        resource_group_name: Resource group name
        location: Azure region
        sku_name: SKU name (e.g., "B_Standard_B1ms")
        storage_size_gb: Storage size in GB
        postgresql_version: PostgreSQL version
        subnet_id: Subnet ID for VNet integration
        high_availability: Enable high availability
        backup_retention_days: Backup retention days
        geo_redundant_backup: Enable geo-redundant backup
        databases: List of database names to create
        key_vault: Key Vault for storing admin password
        tags: Resource tags

    Returns:
        PostgreSQL Server resource

    Note:
        This function signature does not match the actual create_postgres_server
        from database.py which requires vnet_id, config, and admin_password.
        The caller (__main__.py) should be updated to use create_postgres_server
        and create_databases directly from database.py module.
    """
    # This function cannot be properly implemented without config and admin_password
    # which are required by the actual create_postgres_server function
    raise NotImplementedError(
        "create_postgres_flexible_server is a deprecated helper function. "
        "Please use create_postgres_server from database.py module instead, "
        "which requires: vnet_id, postgres_subnet_id, config (LLMoxieConfig), "
        "admin_password, and tags."
    )


def create_mlflow_app(
    name: str,
    resource_group_name: Output[str],
    location: str,
    container_env_id: Output[str],
    image: str,
    port: int,
    cpu: float,
    memory: str,
    min_replicas: int,
    max_replicas: int,
    env_vars: dict[str, str],
    key_vault: azure_native.keyvault.Vault,
    key_vault_secret_refs: dict[str, str],
    managed_identity_id: Output[str] | None = None,
    tags: dict[str, str] | None = None,
    opts: pulumi.ResourceOptions | None = None,
    custom_domains: list[CustomDomainConfig] | None = None,
    ingress_external: bool = True,
) -> azure_native.app.ContainerApp:
    """Create MLflow Container App.

    Args:
        name: Container app name
        resource_group_name: Resource group name
        location: Azure region
        container_env_id: Container Apps Environment ID
        image: Container image URL
        port: Container port
        cpu: CPU allocation
        memory: Memory allocation
        min_replicas: Minimum replicas
        max_replicas: Maximum replicas
        env_vars: Environment variables
        key_vault: Key Vault for secrets
        key_vault_secret_refs: Map of env var name to Key Vault secret name
        managed_identity_id: Resource ID of user-assigned managed identity with Key Vault access
        tags: Resource tags
        opts: Pulumi resource options
        custom_domains: Hostnames to bind to existing managed certificates
        ingress_external: Make ingress externally accessible

    Returns:
        ContainerApp resource

    Note:
        This function expects the following secrets to already exist in Key Vault:
        - "db-connection-string-mlflow-db": Database connection string for MLflow database
        - "mlflow-artifact-root": Azure Blob Storage artifact root URL (wasbs://...)
        - "storage-connection-string": Azure Storage connection string for authentication

        The MLflow container app will use:
        - PostgreSQL backend for tracking metadata (MLFLOW_BACKEND_STORE_URI)
        - Azure Blob Storage for artifact storage (MLFLOW_DEFAULT_ARTIFACT_ROOT)
        - Azure Storage connection string for blob authentication (AZURE_STORAGE_CONNECTION_STRING)
    """
    # Extract environment from name if present (format: "project-mlflow" or "project-env-mlflow")
    # Default to "dev" if not found
    environment = "dev"
    if "-" in name:
        parts = name.split("-")
        # Try to find environment in the name parts
        for part in parts:
            if part in ["dev", "staging", "prod", "test"]:
                environment = part
                break

    # key_vault_secret_refs is passed as an argument

    # Create container app
    return create_container_app_with_key_vault_secrets(
        app_name=name,
        resource_group_name=resource_group_name,
        location=location,
        managed_environment_id=container_env_id,
        key_vault_uri=key_vault.properties.vault_uri,
        container_image=image,
        container_port=port,
        cpu=cpu,
        memory=memory,
        min_replicas=min_replicas,
        max_replicas=max_replicas,
        env_vars=env_vars,
        key_vault_secret_refs=key_vault_secret_refs,
        managed_identity_id=managed_identity_id,
        environment=environment,
        tags=tags,
        enable_ingress=True,
        ingress_external=ingress_external,
        custom_domains=custom_domains,
        health_probe_path="/health",
        opts=opts,
    )


SSO_ONLY_LOGIN_SETTING = "disable_password_login_when_sso_enabled"


def apply_sso_only_login(config_text: str) -> str:
    """Turn off LiteLLM's username/password UI login when the Keycloak login is on.

    LiteLLM's login form otherwise accepts the master key as the admin
    password. The setting goes into ``general_settings`` of the mounted copy
    only; a value the operator already set there is kept, and the rest of the
    file (including comments) is unchanged.

    Args:
        config_text: LiteLLM config YAML

    Returns:
        The config YAML with ``general_settings.disable_password_login_when_sso_enabled``
    """
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 4096
    data = yaml.load(config_text)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("LiteLLM config must be a YAML mapping")

    general_settings = data.get("general_settings")
    if general_settings is None:
        data["general_settings"] = {SSO_ONLY_LOGIN_SETTING: True}
    elif isinstance(general_settings, dict):
        general_settings.setdefault(SSO_ONLY_LOGIN_SETTING, True)
    else:
        raise ValueError("LiteLLM config general_settings must be a mapping")

    out = io.StringIO()
    yaml.dump(data, out)
    return out.getvalue()


def create_litellm_app(
    name: str,
    resource_group_name: Output[str],
    location: str,
    container_env_id: Output[str],
    container_env_name: Output[str],
    image: str,
    port: int,
    cpu: float,
    memory: str,
    min_replicas: int,
    max_replicas: int,
    env_vars: dict[str, str],
    key_vault: azure_native.keyvault.Vault,
    key_vault_secret_refs: dict[str, str],
    config_file: str | None = None,
    managed_identity_id: Output[str] | None = None,
    tags: dict[str, str] | None = None,
    opts: pulumi.ResourceOptions | None = None,
    extra_modules: list[Path] | None = None,
    revision_suffix: str | None = None,
    refresh_trigger: str | None = None,
    custom_domains: list[CustomDomainConfig] | None = None,
    redis_enabled: bool = False,
    redis_clustering_policy: str = "EnterpriseCluster",
    sso_only_login: bool = False,
    proxy: LiteLLMProxyConfig | None = None,
    ip_security_restrictions: list[IPSecurityRestrictionConfig] | None = None,
    ingress_external: bool = True,
) -> azure_native.app.ContainerApp:
    """Create LiteLLM Container App.

    Args:
        name: Container app name
        resource_group_name: Resource group name
        location: Azure region
        container_env_id: Container Apps Environment ID
        container_env_name: Container Apps Environment name
        image: Container image URL
        port: Container port
        cpu: CPU allocation
        memory: Memory allocation
        min_replicas: Minimum replicas
        max_replicas: Maximum replicas
        env_vars: Environment variables
        key_vault: Key Vault for secrets
        key_vault_secret_refs: Map of env var name to Key Vault secret name
        config_file: Path to LiteLLM config file (will be read and mounted as a secret volume)
        managed_identity_id: Resource ID of user-assigned managed identity with Key Vault access
        tags: Resource tags
        opts: Pulumi resource options
        extra_modules: List of additional local Python modules to read and mount as secrets (for custom callbacks, etc.)
        revision_suffix: Revision name suffix (optional)
        refresh_trigger: Fixed REFRESH_TRIGGER value (defaults to the current time)
        custom_domains: Hostnames to bind to existing managed certificates
        redis_enabled: Add router_settings.redis_* to the mounted LiteLLM config
        redis_clustering_policy: Redis clustering policy, which decides whether
            LiteLLM must group rate-limit keys by hash slot
        sso_only_login: Add general_settings.disable_password_login_when_sso_enabled
            to the mounted LiteLLM config, unless the file already sets it
        proxy: Traefik sidecar settings. When enabled, ingress targets Traefik,
            LiteLLM listens on 127.0.0.1 only, and LiteLLM's probes go through
            Traefik's health route.
        ip_security_restrictions: Ingress IP rules for the whole app
        ingress_external: Make ingress externally accessible

    Returns:
        ContainerApp resource

    Note:
        This function expects the following secrets to already exist in Key Vault:
        - "db-connection-string-litellm-db": Database connection string for LiteLLM database
        - "litellm-master-key": LiteLLM master key
        - "azure-api-base": Azure OpenAI API base URL
        - "azure-api-key": Azure OpenAI API key
        - "azure-api-version": Azure OpenAI API version
        - "mlflow-experiment-name": MLflow experiment name
        - "mlflow-tracking-uri": MLflow tracking URI
        These secrets should be created before calling this function.

        If config_file is provided:
        - The config file content is read and stored as an inline secret
        - A secret volume is created mounting the config as /app/config/config.yaml
        - The container is configured with --config /app/config/config.yaml argument
    """
    # Extract environment from name if present (format: "project-litellm" or "project-env-litellm")
    # Default to "dev" if not found
    environment = "dev"
    if "-" in name:
        parts = name.split("-")
        # Try to find environment in the name parts
        for part in parts:
            if part in ["dev", "staging", "prod", "test"]:
                environment = part
                break

    # key_vault_secret_refs is passed as an argument

    # Prepare volumes, volume mounts, and inline secrets if config file is provided
    volumes = None
    volume_mounts = None
    command_args = None
    inline_secrets = None

    if config_file:

        def read_file_content(file_path: Path) -> str:
            """Read file content and return as string."""
            if not file_path.exists():
                raise FileNotFoundError(f"File not found: {file_path}")
            with open(file_path, "r") as f:
                return f.read()

        # Both config.yaml and custom modules need to be mounted into the same volume
        # so LiteLLM can find the callback module in the same directory as config
        inline_secrets = {}
        secret_volume_items = []
        all_files = (extra_modules or []) + [Path(config_file)]
        config_filename = Path(config_file).name

        for file_path in all_files:
            secret_name = (
                file_path.name.replace(".", "-").replace(" ", "-").replace("_", "-")
            )
            content = read_file_content(file_path)
            # The config file is shared across environments, so the Redis block
            # is added only where Redis is deployed. Without Redis the file is
            # mounted unchanged.
            if redis_enabled and file_path == Path(config_file):
                content = apply_redis_router_settings(
                    content, clustering_policy=redis_clustering_policy
                )
            if sso_only_login and file_path == Path(config_file):
                content = apply_sso_only_login(content)
            inline_secrets[secret_name] = content
            secret_volume_items.append(
                azure_native.app.SecretVolumeItemArgs(
                    secret_ref=secret_name,
                    path=file_path.name,
                )
            )

        # Configure volume and volume mount that references the secret
        volumes = [
            azure_native.app.VolumeArgs(
                name="litellm-config-volume",
                storage_type="Secret",
                secrets=secret_volume_items,
            )
        ]

        volume_mounts = [
            azure_native.app.VolumeMountArgs(
                volume_name="litellm-config-volume",
                mount_path="/app/config",  # Mount directory
            )
        ]

        # LiteLLM expects: --config /app/config/<actual-config-filename>
        command_args = ["--config", f"/app/config/{config_filename}"]

    proxy_enabled = bool(proxy and proxy.enabled)
    sidecars = None
    if proxy_enabled:
        # Only the sidecar can reach LiteLLM. LiteLLM reads its bind address
        # from --host (env HOST); LITELLM_HOST is not used by LiteLLM.
        command_args = [*(command_args or []), "--host", "127.0.0.1"]
        dynamic_config = render_dynamic_config(proxy, port)
        digest = policy_digest(proxy, dynamic_config)
        inline_secrets = {
            **(inline_secrets or {}),
            TRAEFIK_DYNAMIC_SECRET: dynamic_config,
        }
        volumes = [*(volumes or []), build_traefik_volume()]
        sidecars = [build_traefik_container(proxy, digest)]
        if revision_suffix:
            revision_suffix = policy_revision_suffix(revision_suffix, digest)

    # Create container app
    return create_container_app_with_key_vault_secrets(
        app_name=name,
        resource_group_name=resource_group_name,
        location=location,
        managed_environment_id=container_env_id,
        key_vault_uri=key_vault.properties.vault_uri,
        container_image=image,
        container_port=port,
        cpu=cpu,
        memory=memory,
        min_replicas=min_replicas,
        max_replicas=max_replicas,
        env_vars=env_vars,
        key_vault_secret_refs=key_vault_secret_refs,
        inline_secrets=inline_secrets,
        managed_identity_id=managed_identity_id,
        command_args=command_args,
        volumes=volumes,
        volume_mounts=volume_mounts,
        environment=environment,
        tags=tags,
        enable_ingress=True,
        ingress_external=ingress_external,
        revision_suffix=revision_suffix,
        refresh_trigger=refresh_trigger,
        custom_domains=custom_domains,
        sidecars=sidecars,
        ingress_target_port=proxy.port if proxy_enabled else None,
        health_probe_port=proxy.port if proxy_enabled else None,
        health_probe_path=proxy.health_paths[0]
        if proxy_enabled
        else "/health/liveliness",
        ip_security_restrictions=ip_security_restrictions,
        opts=opts,
    )


def create_edge_app(
    name: str,
    resource_group_name: Output[str],
    location: str,
    container_env_id: Output[str],
    config: LLMoxieConfig,
    backends: dict[str, pulumi.Input[str]],
    tags: dict[str, str] | None = None,
    opts: pulumi.ResourceOptions | None = None,
) -> azure_native.app.ContainerApp:
    """Create the standalone Traefik edge Container App.

    The edge is the stack's only public entry point. It routes by Host to the
    backends, which take internal ingress.

    Args:
        name: Container app name
        resource_group_name: Resource group name
        location: Azure region
        container_env_id: Container Apps Environment ID
        config: Full stack config (the edge, LiteLLM and MLflow sections)
        backends: Backend FQDNs keyed "litellm" / "mlflow", for enabled backends
            only. They become https:// URLs in the rendered Traefik config.
        tags: Resource tags
        opts: Pulumi resource options

    Returns:
        ContainerApp resource
    """
    edge = config.edge

    environment = container_app_environment(name)

    def render(fqdns: dict[str, str]) -> dict[str, str]:
        dynamic_config = render_edge_dynamic_config(
            config, {key: f"https://{fqdn}" for key, fqdn in fqdns.items()}
        )
        return {
            "dynamic": dynamic_config,
            "digest": edge_policy_digest(edge, dynamic_config),
        }

    rendered = Output.all(**backends).apply(render)
    digest = rendered.apply(lambda r: r["digest"])
    revision_suffix = (
        digest.apply(lambda d: policy_revision_suffix(edge.revision_suffix, d))
        if edge.revision_suffix
        else None
    )

    return create_container_app_with_key_vault_secrets(
        app_name=name,
        resource_group_name=resource_group_name,
        location=location,
        managed_environment_id=container_env_id,
        # The edge holds no Key Vault secrets, so the URI is never read.
        key_vault_uri=Output.from_input(""),
        container_image=edge.image,
        container_port=edge.port,
        cpu=edge.cpu,
        memory=edge.memory,
        min_replicas=edge.min_replicas,
        max_replicas=edge.max_replicas,
        env_vars={POLICY_DIGEST_ENV: digest},
        inline_secrets={TRAEFIK_DYNAMIC_SECRET: rendered.apply(lambda r: r["dynamic"])},
        command_args=build_edge_static_args(edge),
        volumes=[build_traefik_volume()],
        volume_mounts=[
            azure_native.app.VolumeMountArgs(
                volume_name=TRAEFIK_VOLUME_NAME, mount_path=TRAEFIK_CONFIG_DIR
            )
        ],
        environment=environment,
        tags=tags,
        enable_ingress=True,
        ingress_external=True,
        revision_suffix=revision_suffix,
        refresh_trigger=edge.refresh_trigger,
        custom_domains=edge.custom_domains,
        health_probe_port=edge.ping_port,
        health_probe_path=EDGE_PING_PATH,
        opts=opts,
    )
