import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Check,
  ChevronDown,
  ChevronRight,
  Download,
  ExternalLink,
  FolderOpen,
  Info,
  KeyRound,
  Loader2,
  Minus,
  Monitor,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import {
  activateLicense,
  checkSystemVersion,
  downloadDiagnosticsBundle,
  formatBytes,
  getDesktopBridge,
  getLicenseStatus,
  removeLicense,
  type LicenseEdition,
  type LicenseStatusResponse,
  type ProbelabRuntimeInfo,
  type VersionCheckResponse,
} from '../apiCommercial';
import { Badge, SettingsGroup, SettingsRow, StatusBanner } from './ui';

const textareaCls =
  'w-full rounded-lg border px-3 py-2 text-[12.5px] font-mono outline-none dl-interactive bg-[var(--dl-subtle)] border-[var(--dl-border)] text-[var(--dl-text)] focus:border-[var(--dl-border-strong)]';

const EDITION_LABEL: Record<LicenseEdition, string> = {
  community: 'Community',
  pro: 'Pro',
  lab: 'Lab',
};

const EDITION_BADGE_VARIANT: Record<LicenseEdition, 'neutral' | 'info' | 'ok'> = {
  community: 'neutral',
  pro: 'info',
  lab: 'ok',
};

const LICENSE_STATUS_META: Record<
  LicenseStatusResponse['status'],
  { label: string; variant: 'neutral' | 'ok' | 'warn' | 'err' }
> = {
  community_default: { label: '社区免费版', variant: 'neutral' },
  active: { label: '离线验签有效', variant: 'ok' },
  expired: { label: '已过期（已回退社区版）', variant: 'warn' },
  invalid_format: { label: '格式无效（已回退社区版）', variant: 'err' },
  invalid_signature: { label: '验签未通过（已回退社区版）', variant: 'err' },
};

function formatDate(raw: string | null | undefined): string {
  if (!raw) return '永久有效';
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  return d.toISOString().slice(0, 10);
}

interface EntitlementRow {
  label: string;
  available: boolean;
  valueText?: string;
}

export interface DiagnosticsUpdatePanelProps {
  appVersion?: string;
}

/**
 * Card A: Desktop runtime controls, redacted diagnostics bundle export, and strict offline-by-default version check.
 */
export const DiagnosticsUpdatePanel: React.FC<DiagnosticsUpdatePanelProps> = ({
  appVersion = '1.1.0',
}) => {
  const desktopBridge = useMemo(() => getDesktopBridge(), []);
  const isDesktop = Boolean(
    desktopBridge &&
      (desktopBridge.openLogDir || desktopBridge.getRuntimeInfo || desktopBridge.retryBackend),
  );

  const [runtimeInfo, setRuntimeInfo] = useState<ProbelabRuntimeInfo | null>(null);
  const [runtimeOpen, setRuntimeOpen] = useState(false);
  const [loadingRuntime, setLoadingRuntime] = useState(false);
  const [runtimeErr, setRuntimeErr] = useState('');

  const [confirmRestart, setConfirmRestart] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [restartMsg, setRestartMsg] = useState('');

  const [exportingDiag, setExportingDiag] = useState(false);
  const [diagStatus, setDiagStatus] = useState<{ ok: boolean; text: string } | null>(null);

  const [allowNetworkCheck, setAllowNetworkCheck] = useState(false);
  const [checkingVersion, setCheckingVersion] = useState(false);
  const [versionResult, setVersionResult] = useState<VersionCheckResponse | null>(null);
  const [versionErr, setVersionErr] = useState('');

  const handleToggleRuntimeInfo = useCallback(async () => {
    if (runtimeOpen) {
      setRuntimeOpen(false);
      return;
    }
    setRuntimeOpen(true);
    if (!desktopBridge?.getRuntimeInfo) return;
    setRuntimeErr('');
    setLoadingRuntime(true);
    try {
      const info = await desktopBridge.getRuntimeInfo();
      setRuntimeInfo(info);
    } catch (err) {
      setRuntimeErr(err instanceof Error ? err.message : '读取运行环境信息失败。');
    } finally {
      setLoadingRuntime(false);
    }
  }, [desktopBridge, runtimeOpen]);

  const handleOpenLogDir = useCallback(() => {
    desktopBridge?.openLogDir?.();
  }, [desktopBridge]);

  const handleRestartBackend = useCallback(async () => {
    if (!desktopBridge?.retryBackend) return;
    setConfirmRestart(false);
    setRestarting(true);
    setRestartMsg('');
    setRuntimeErr('');
    try {
      await desktopBridge.retryBackend();
      setRestartMsg('已触发本地后端引擎重启。');
    } catch (err) {
      setRuntimeErr(err instanceof Error ? err.message : '重启本地后端失败。');
    } finally {
      setRestarting(false);
    }
  }, [desktopBridge]);

  const handleDownloadDiagnostics = useCallback(async () => {
    setExportingDiag(true);
    setDiagStatus(null);
    try {
      const res = await downloadDiagnosticsBundle();
      setDiagStatus({
        ok: true,
        text: `已导出脱敏诊断包：${res.filename}（${formatBytes(res.sizeBytes)}）`,
      });
    } catch (err) {
      setDiagStatus({
        ok: false,
        text: err instanceof Error ? err.message : '导出脱敏诊断包失败。',
      });
    } finally {
      setExportingDiag(false);
    }
  }, []);

  const handleCheckVersion = useCallback(async () => {
    setCheckingVersion(true);
    setVersionErr('');
    try {
      const res = await checkSystemVersion(allowNetworkCheck);
      setVersionResult(res);
    } catch (err) {
      setVersionErr(err instanceof Error ? err.message : '版本检测失败。');
    } finally {
      setCheckingVersion(false);
    }
  }, [allowNetworkCheck]);

  const displayVersion = runtimeInfo?.appVersion || versionResult?.current_version || appVersion;

  return (
    <SettingsGroup
      title="桌面运行与脱敏诊断包"
      note={isDesktop ? '桌面客户端' : '浏览器模式'}
    >
      {/* Desktop runtime row */}
      <SettingsRow
        icon={<Monitor className="h-4 w-4" />}
        title="运行环境与本地引擎"
        badge={
          isDesktop ? (
            <Badge variant="ok" dot>
              桌面原生桥接已连接
            </Badge>
          ) : (
            <Badge variant="neutral">浏览器模式</Badge>
          )
        }
        description={
          isDesktop
            ? '可直接查看本地运行日志、环境状态或在引擎异常时执行重启。'
            : '当前通过浏览器访问后端服务，日志目录与引擎重启仅在桌面客户端可用。'
        }
        control={
          isDesktop ? (
            <div className="flex flex-wrap items-center justify-end gap-1.5">
              {desktopBridge?.openLogDir && (
                <button
                  type="button"
                  onClick={handleOpenLogDir}
                  className="dl-btn dl-btn-outline dl-btn-sm"
                >
                  <FolderOpen className="h-3.5 w-3.5" />
                  <span>打开日志目录</span>
                </button>
              )}
              {desktopBridge?.getRuntimeInfo && (
                <button
                  type="button"
                  onClick={handleToggleRuntimeInfo}
                  className="dl-btn dl-btn-secondary dl-btn-sm"
                >
                  <Info className="h-3.5 w-3.5" />
                  <span>查看运行环境</span>
                </button>
              )}
              {desktopBridge?.retryBackend && !confirmRestart && (
                <button
                  type="button"
                  disabled={restarting}
                  onClick={() => setConfirmRestart(true)}
                  className="dl-btn dl-btn-outline dl-btn-sm"
                >
                  {restarting ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RotateCcw className="h-3.5 w-3.5" />
                  )}
                  <span>重启本地后端</span>
                </button>
              )}
              {desktopBridge?.retryBackend && confirmRestart && (
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    disabled={restarting}
                    onClick={handleRestartBackend}
                    className="dl-btn dl-btn-sm border"
                    style={{
                      color: 'var(--dl-status-warn)',
                      backgroundColor: 'var(--dl-status-warn-bg)',
                      borderColor: 'var(--dl-status-warn-border)',
                    }}
                  >
                    确认重启
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmRestart(false)}
                    className="dl-btn dl-btn-ghost dl-btn-sm"
                  >
                    取消
                  </button>
                </div>
              )}
            </div>
          ) : undefined
        }
        below={
          (runtimeOpen || runtimeErr || restartMsg) && (
            <div className="space-y-2">
              {runtimeErr && (
                <StatusBanner variant="error" appearance="inline" onDismiss={() => setRuntimeErr('')}>
                  {runtimeErr}
                </StatusBanner>
              )}
              {restartMsg && (
                <StatusBanner variant="success" appearance="inline" onDismiss={() => setRestartMsg('')}>
                  {restartMsg}
                </StatusBanner>
              )}
              {runtimeOpen && (
                <div
                  className="rounded-lg border p-3 text-[12px] dl-tabular"
                  style={{
                    borderColor: 'var(--dl-border)',
                    backgroundColor: 'var(--dl-subtle)',
                  }}
                >
                  {loadingRuntime ? (
                    <div className="flex items-center gap-2" style={{ color: 'var(--dl-text-muted)' }}>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      <span>正在读取桌面运行信息...</span>
                    </div>
                  ) : runtimeInfo ? (
                    <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1.5">
                      <div className="flex items-baseline justify-between gap-3">
                        <dt style={{ color: 'var(--dl-text-muted)' }}>平台与架构</dt>
                        <dd className="font-mono" style={{ color: 'var(--dl-text)' }}>
                          {runtimeInfo.platform} / {runtimeInfo.arch}
                        </dd>
                      </div>
                      <div className="flex items-baseline justify-between gap-3">
                        <dt style={{ color: 'var(--dl-text-muted)' }}>构建模式</dt>
                        <dd style={{ color: 'var(--dl-text)' }}>
                          {runtimeInfo.isPackaged ? '安装包发行版' : '本地开发模式'}
                        </dd>
                      </div>
                      <div className="flex items-baseline justify-between gap-3">
                        <dt style={{ color: 'var(--dl-text-muted)' }}>客户端版本</dt>
                        <dd className="font-mono" style={{ color: 'var(--dl-text)' }}>
                          v{runtimeInfo.appVersion}
                        </dd>
                      </div>
                      <div className="flex items-baseline justify-between gap-3">
                        <dt style={{ color: 'var(--dl-text-muted)' }}>后端地址</dt>
                        <dd className="font-mono truncate" style={{ color: 'var(--dl-text)' }}>
                          {runtimeInfo.backendUrl || '未连接'}
                        </dd>
                      </div>
                      <div className="sm:col-span-2 flex items-baseline justify-between gap-3 min-w-0">
                        <dt className="shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                          数据目录
                        </dt>
                        <dd
                          className="font-mono truncate text-right"
                          title={runtimeInfo.dataDir}
                          style={{ color: 'var(--dl-text)' }}
                        >
                          {runtimeInfo.dataDir}
                        </dd>
                      </div>
                      <div className="sm:col-span-2 flex items-baseline justify-between gap-3 min-w-0">
                        <dt className="shrink-0" style={{ color: 'var(--dl-text-muted)' }}>
                          日志文件
                        </dt>
                        <dd
                          className="font-mono truncate text-right"
                          title={runtimeInfo.logFile}
                          style={{ color: 'var(--dl-text)' }}
                        >
                          {runtimeInfo.logFile}
                        </dd>
                      </div>
                    </dl>
                  ) : (
                    <span style={{ color: 'var(--dl-text-muted)' }}>暂无可显示的桌面运行信息。</span>
                  )}
                </div>
              )}
            </div>
          )
        }
      />

      {/* Redacted diagnostics bundle row */}
      <SettingsRow
        icon={<ShieldCheck className="h-4 w-4" />}
        title="导出脱敏诊断包 (.zip)"
        description="自动剔除 API Key、本机用户名路径与自定义保密词库，绝不上传任何数据。"
        control={
          <button
            type="button"
            disabled={exportingDiag}
            onClick={handleDownloadDiagnostics}
            className="dl-btn dl-btn-outline dl-btn-sm"
          >
            {exportingDiag ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Download className="h-3.5 w-3.5" />
            )}
            <span>{exportingDiag ? '正在生成...' : '导出脱敏诊断包 (.zip)'}</span>
          </button>
        }
        below={
          diagStatus && (
            <StatusBanner
              variant={diagStatus.ok ? 'success' : 'error'}
              appearance="inline"
              onDismiss={() => setDiagStatus(null)}
            >
              {diagStatus.text}
            </StatusBanner>
          )
        }
      />

      {/* Version check row */}
      <SettingsRow
        icon={<RefreshCw className="h-4 w-4" />}
        title="版本与更新检测"
        badge={
          <Badge variant="neutral" mono>
            v{displayVersion}
          </Badge>
        }
        description="默认严格离线执行，仅在显式勾选允许联网后才会向更新清单发起 HTTPS 请求。"
        control={
          <div className="flex flex-wrap items-center justify-end gap-2.5">
            <label
              className="inline-flex items-center gap-1.5 text-[12px] select-none cursor-pointer"
              style={{ color: 'var(--dl-text-secondary)' }}
            >
              <input
                type="checkbox"
                checked={allowNetworkCheck}
                onChange={(e) => setAllowNetworkCheck(e.target.checked)}
                className="h-3.5 w-3.5 rounded"
              />
              <span>允许联网检测</span>
            </label>
            <button
              type="button"
              disabled={checkingVersion}
              onClick={handleCheckVersion}
              className="dl-btn dl-btn-secondary dl-btn-sm"
            >
              {checkingVersion ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              <span>检查更新</span>
            </button>
          </div>
        }
        below={
          (versionErr || versionResult) && (
            <div className="space-y-2">
              {versionErr && (
                <StatusBanner variant="error" appearance="inline" onDismiss={() => setVersionErr('')}>
                  {versionErr}
                </StatusBanner>
              )}
              {versionResult && (
                <StatusBanner
                  variant={
                    versionResult.status === 'update_available'
                      ? 'info'
                      : versionResult.status === 'up_to_date'
                        ? 'success'
                        : 'info'
                  }
                  appearance="card"
                  title={
                    versionResult.status === 'update_available'
                      ? `发现新版本 v${versionResult.latest_version}`
                      : versionResult.status === 'up_to_date'
                        ? `当前已是最新版本（v${versionResult.current_version}）`
                        : '已按离线策略跳过联网检测'
                  }
                  onDismiss={() => setVersionResult(null)}
                >
                  <div className="space-y-1.5 text-[12px] dl-tabular">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant="neutral" mono>
                        {versionResult.status}
                      </Badge>
                      <span>
                        当前 v{versionResult.current_version}
                        {versionResult.latest_version !== versionResult.current_version
                          ? ` → 最新 v${versionResult.latest_version}`
                          : ''}
                      </span>
                      <span>· {versionResult.network_used ? '已使用 HTTPS 联网' : '未发起网络请求'}</span>
                    </div>
                    {versionResult.reason && <p>{versionResult.reason}</p>}
                    {versionResult.release_notes && (
                      <p className="whitespace-pre-line">{versionResult.release_notes}</p>
                    )}
                    {versionResult.sha256 && (
                      <div className="flex items-center gap-1.5 min-w-0">
                        <span className="shrink-0 opacity-80">SHA-256:</span>
                        <code
                          className="font-mono text-[11.5px] truncate"
                          title={versionResult.sha256}
                        >
                          {versionResult.sha256}
                        </code>
                      </div>
                    )}
                    {versionResult.download_url && versionResult.download_url.startsWith('https://') && (
                      <a
                        href={versionResult.download_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 font-medium underline underline-offset-2"
                      >
                        <span>打开官方下载链接</span>
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                </StatusBanner>
              )}
            </div>
          )
        }
      />
    </SettingsGroup>
  );
};

export interface LicenseManagementPanelProps {
  onStatusChange?: (status: LicenseStatusResponse) => void;
}

/**
 * Card B: Offline commercial licensing verification, entitlements comparison, and activation/removal controls.
 */
export const LicenseManagementPanel: React.FC<LicenseManagementPanelProps> = ({
  onStatusChange,
}) => {
  const [license, setLicense] = useState<LicenseStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadErr, setLoadErr] = useState('');

  const [activateOpen, setActivateOpen] = useState(false);
  const [licenseKeyInput, setLicenseKeyInput] = useState('');
  const [activating, setActivating] = useState(false);
  const [actionFeedback, setActionFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const [confirmRemove, setConfirmRemove] = useState(false);
  const [removing, setRemoving] = useState(false);

  const refreshStatus = useCallback(async () => {
    setLoading(true);
    setLoadErr('');
    try {
      const res = await getLicenseStatus();
      setLicense(res);
      onStatusChange?.(res);
    } catch (err) {
      setLoadErr(err instanceof Error ? err.message : '读取许可证状态失败。');
    } finally {
      setLoading(false);
    }
  }, [onStatusChange]);

  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);

  const handleActivate = useCallback(async () => {
    const trimmed = licenseKeyInput.trim();
    if (!trimmed) {
      setActionFeedback({ ok: false, text: '请先粘贴 PL1.... 格式的离线许可证密钥。' });
      return;
    }
    setActivating(true);
    setActionFeedback(null);
    try {
      const res = await activateLicense(trimmed);
      setLicense(res);
      setLicenseKeyInput('');
      setActivateOpen(false);
      setActionFeedback({
        ok: true,
        text: `许可证离线验签通过，已切换为 ${EDITION_LABEL[res.edition]} 版。`,
      });
      onStatusChange?.(res);
    } catch (err) {
      setActionFeedback({
        ok: false,
        text: err instanceof Error ? err.message : '许可证激活失败，请检查密钥是否完整。',
      });
    } finally {
      setActivating(false);
    }
  }, [licenseKeyInput, onStatusChange]);

  const handleRemove = useCallback(async () => {
    setConfirmRemove(false);
    setRemoving(true);
    setActionFeedback(null);
    try {
      const res = await removeLicense();
      setLicense(res);
      setActionFeedback({
        ok: true,
        text: res.removed
          ? '已移除本地许可证并安全回退为社区版，全部本地数据与导出功能保持可用。'
          : '当前未安装本地许可证文件。',
      });
      onStatusChange?.(res);
    } catch (err) {
      setActionFeedback({
        ok: false,
        text: err instanceof Error ? err.message : '移除许可证失败。',
      });
    } finally {
      setRemoving(false);
    }
  }, [onStatusChange]);

  const edition: LicenseEdition = license?.edition ?? 'community';
  const statusMeta = license ? LICENSE_STATUS_META[license.status] : null;
  const entitlements = license?.entitlements;
  const hasInstalledToken = Boolean(license && license.status !== 'community_default');

  const coreLocalRights: EntitlementRow[] = [
    { label: '本地数据与知识库读写', available: entitlements?.can_read_local_data ?? true },
    { label: '便携归档 .probelab.zip 导出', available: entitlements?.can_export_archive ?? true },
    { label: '论文稿件与 Word 导出', available: entitlements?.can_export_paper ?? true },
    { label: '离线统计拟合与出图', available: entitlements?.can_run_offline_stats ?? true },
  ];

  const commercialRights: EntitlementRow[] = [
    {
      label: '并行智能体上限',
      available: true,
      valueText: `${entitlements?.max_parallel_agents ?? 2} 路`,
    },
    { label: '多模型联合议会', available: Boolean(entitlements?.multi_model_council) },
    { label: '批量文献矩阵提炼', available: Boolean(entitlements?.batch_literature_matrix) },
    { label: '实验室席位与团队管理', available: Boolean(entitlements?.team_seat_management) },
  ];

  return (
    <SettingsGroup
      title="商业许可证与版本权益（本地离线验签）"
      note="RFC 8032 Ed25519 / HMAC"
    >
      {/* License summary */}
      <SettingsRow
        icon={<KeyRound className="h-4 w-4" />}
        title={
          <span className="inline-flex items-center gap-2 flex-wrap">
            <span>当前授权版本</span>
            <Badge variant={EDITION_BADGE_VARIANT[edition]} size="md">
              {EDITION_LABEL[edition]}
            </Badge>
            {statusMeta && (
              <Badge variant={statusMeta.variant} dot>
                {statusMeta.label}
              </Badge>
            )}
          </span>
        }
        description={
          loading
            ? '正在执行本地离线验签...'
            : license
              ? license.valid && license.status === 'active'
                ? `授权对象：${license.licensee || '未命名授权'} · ${license.seats} 席位 · 到期日：${formatDate(license.expires_at)}`
                : '本地数据、文献库、复现与论文导出永不锁定。'
              : '无法获取授权状态，默认保留全部本地数据访问与导出权益。'
        }
        control={
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={loading}
              onClick={refreshStatus}
              aria-label="重新验签许可证"
              title="重新验签"
              className="dl-btn dl-btn-ghost dl-btn-sm px-2"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
            {hasInstalledToken && !confirmRemove && (
              <button
                type="button"
                disabled={removing}
                onClick={() => setConfirmRemove(true)}
                className="dl-btn dl-btn-danger-ghost dl-btn-sm"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>移除许可证</span>
              </button>
            )}
            {hasInstalledToken && confirmRemove && (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  disabled={removing}
                  onClick={handleRemove}
                  className="dl-btn dl-btn-sm border"
                  style={{
                    color: 'var(--dl-status-err)',
                    backgroundColor: 'var(--dl-status-err-bg)',
                    borderColor: 'var(--dl-status-err-border)',
                  }}
                >
                  {removing ? '移除中...' : '确认移除'}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmRemove(false)}
                  className="dl-btn dl-btn-ghost dl-btn-sm"
                >
                  取消
                </button>
              </div>
            )}
          </div>
        }
        below={
          <div className="space-y-2.5">
            {loadErr && (
              <StatusBanner variant="warning" appearance="inline" onRetry={refreshStatus}>
                {loadErr}
              </StatusBanner>
            )}
            {actionFeedback && (
              <StatusBanner
                variant={actionFeedback.ok ? 'success' : 'error'}
                appearance="inline"
                onDismiss={() => setActionFeedback(null)}
              >
                {actionFeedback.text}
              </StatusBanner>
            )}
            {license && license.status !== 'community_default' && license.status !== 'active' && (
              <StatusBanner variant={license.status === 'expired' ? 'warning' : 'error'} appearance="inline">
                {license.message}
              </StatusBanner>
            )}

            {/* Compact 2-column entitlements comparison */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div
                className="rounded-lg border p-3 space-y-2"
                style={{
                  borderColor: 'var(--dl-border)',
                  backgroundColor: 'var(--dl-subtle)',
                }}
              >
                <div
                  className="text-[12px] font-medium"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  本地数据主权（全版本永久开放）
                </div>
                <ul className="space-y-1.5">
                  {coreLocalRights.map((item) => (
                    <li
                      key={item.label}
                      className="flex items-center justify-between gap-2 text-[12px]"
                      style={{ color: 'var(--dl-text)' }}
                    >
                      <span>{item.label}</span>
                      <span
                        className="inline-flex items-center gap-1 shrink-0"
                        style={{ color: 'var(--dl-status-ok)' }}
                      >
                        <Check className="h-3.5 w-3.5" />
                        <span>已包含</span>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>

              <div
                className="rounded-lg border p-3 space-y-2"
                style={{
                  borderColor: 'var(--dl-border)',
                  backgroundColor: 'var(--dl-subtle)',
                }}
              >
                <div
                  className="text-[12px] font-medium"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  版本增强能力（{EDITION_LABEL[edition]}）
                </div>
                <ul className="space-y-1.5">
                  {commercialRights.map((item) => (
                    <li
                      key={item.label}
                      className="flex items-center justify-between gap-2 text-[12px]"
                      style={{
                        color: item.available ? 'var(--dl-text)' : 'var(--dl-text-muted)',
                      }}
                    >
                      <span>{item.label}</span>
                      {item.valueText ? (
                        <span
                          className="font-mono dl-tabular shrink-0"
                          style={{ color: 'var(--dl-text)' }}
                        >
                          {item.valueText}
                        </span>
                      ) : item.available ? (
                        <span
                          className="inline-flex items-center gap-1 shrink-0"
                          style={{ color: 'var(--dl-status-ok)' }}
                        >
                          <Check className="h-3.5 w-3.5" />
                          <span>已启用</span>
                        </span>
                      ) : (
                        <span
                          className="inline-flex items-center gap-1 shrink-0"
                          style={{ color: 'var(--dl-text-muted)' }}
                        >
                          <Minus className="h-3.5 w-3.5" />
                          <span>未开通</span>
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            {license && license.status === 'active' && (
              <div
                className="flex flex-wrap items-center gap-x-4 gap-y-1 px-1 text-[11.5px] dl-tabular"
                style={{ color: 'var(--dl-text-muted)' }}
              >
                <span>签名算法：{license.alg || '—'}</span>
                <span>密钥 ID：{license.key_id || '—'}</span>
                <span>签发日期：{formatDate(license.issued_at)}</span>
                <span>离线验签：{license.offline_verified ? '是' : '否'}</span>
              </div>
            )}
          </div>
        }
      />

      {/* Collapsible offline license activation section */}
      <div className="px-[14px] py-[10px]">
        <button
          type="button"
          onClick={() => setActivateOpen((v) => !v)}
          aria-expanded={activateOpen}
          className="dl-interactive flex w-full items-center justify-between gap-2 text-left text-[13px] font-medium"
          style={{ color: 'var(--dl-text)' }}
        >
          <span>激活离线许可证</span>
          {activateOpen ? (
            <ChevronDown className="h-4 w-4" style={{ color: 'var(--dl-text-muted)' }} />
          ) : (
            <ChevronRight className="h-4 w-4" style={{ color: 'var(--dl-text-muted)' }} />
          )}
        </button>

        {activateOpen && (
          <div className="mt-2.5 space-y-2.5">
            <label
              htmlFor="probelab-license-key-input"
              className="block text-[12px]"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              粘贴 <code className="font-mono">PL1....</code> 格式的离线许可证文本，验签与保存均在本机完成。
            </label>
            <textarea
              id="probelab-license-key-input"
              rows={3}
              value={licenseKeyInput}
              onChange={(e) => setLicenseKeyInput(e.target.value)}
              placeholder="PL1.<payload>.<signature>"
              spellCheck={false}
              className={textareaCls}
            />
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11.5px]" style={{ color: 'var(--dl-text-muted)' }}>
                无需联网即可校验 Ed25519 / HMAC 签名，失效后自动回退社区版。
              </span>
              <button
                type="button"
                disabled={activating || !licenseKeyInput.trim()}
                onClick={handleActivate}
                className="dl-btn shrink-0"
                style={{
                  backgroundColor: 'var(--dl-accent)',
                  color: 'var(--dl-accent-fg)',
                }}
              >
                {activating ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    <span>验签中...</span>
                  </>
                ) : (
                  <span>激活</span>
                )}
              </button>
            </div>
          </div>
        )}
      </div>
    </SettingsGroup>
  );
};

export interface CommercialWorkspaceSectionProps {
  appVersion?: string;
  onLicenseStatusChange?: (status: LicenseStatusResponse) => void;
}

/**
 * Modular commercial support section intended for mounting in SettingsModal `workspace` tab.
 */
export const CommercialWorkspaceSection: React.FC<CommercialWorkspaceSectionProps> = ({
  appVersion = '1.1.0',
  onLicenseStatusChange,
}) => (
  <div className="space-y-5">
    <DiagnosticsUpdatePanel appVersion={appVersion} />
    <LicenseManagementPanel onStatusChange={onLicenseStatusChange} />
  </div>
);
