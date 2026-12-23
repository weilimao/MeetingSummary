import { FolderOpenOutlined, RollbackOutlined, SaveOutlined } from "@ant-design/icons";
import { Alert, Button, Card, Checkbox, Input, Space, Tag, Typography } from "antd";
import { useEffect, useState } from "react";
import { configApi } from "../../api/configApi";
import type { TurnAudioStorageController } from "../../hooks/useTurnAudioStorage";
import type { AppConfigPayload, StorageLocationUpdateResult } from "../../types/config";
import { TurnAudioStorageSection } from "./TurnAudioStorageSection";

interface StorageLocationCardProps {
  config: AppConfigPayload | null;
  onUpdateStorageLocation: (payload: {
    data_dir: string;
    migrate_existing: boolean;
    reset_to_default?: boolean;
  }) => Promise<StorageLocationUpdateResult>;
  onStorageChanged?: (res: StorageLocationUpdateResult) => Promise<void> | void;
  turnAudioStorage?: TurnAudioStorageController;
  onNotifySuccess?: (msg: string) => void;
}

type WailsDesktopBridge = {
  go?: {
    main?: {
      App?: {
        SelectDataDirectory?: (defaultDir: string) => Promise<string>;
      };
    };
  };
};

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function StorageLocationCard({
  config,
  onUpdateStorageLocation,
  onStorageChanged,
  turnAudioStorage,
  onNotifySuccess,
}: StorageLocationCardProps) {
  const storage = config?.storage;
  const currentDir = storage?.data_dir || "";
  const defaultDir = storage?.default_data_dir || "";
  const isCustom = Boolean(storage?.is_custom);

  const [targetDir, setTargetDir] = useState<string>("");
  const [migrateExisting, setMigrateExisting] = useState<boolean>(true);
  const [browsing, setBrowsing] = useState<boolean>(false);
  const [saving, setSaving] = useState<boolean>(false);
  const [feedback, setFeedback] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");

  useEffect(() => {
    if (currentDir) {
      setTargetDir(currentDir);
    }
  }, [currentDir]);

  const handleBrowse = async () => {
    setErrorMsg("");
    setBrowsing(true);
    try {
      const wailsApp = (window as unknown as WailsDesktopBridge).go?.main?.App;
      if (wailsApp && typeof wailsApp.SelectDataDirectory === "function") {
        const picked = await wailsApp.SelectDataDirectory(targetDir || currentDir);
        if (picked && picked.trim()) {
          setTargetDir(picked.trim());
        }
        return;
      }
      const res = await configApi.browseStorageDirectory(targetDir || currentDir);
      if (!res.cancelled && res.path) {
        setTargetDir(res.path);
      }
    } catch (err) {
      setErrorMsg(`选择文件夹失败：${(err as Error).message}`);
    } finally {
      setBrowsing(false);
    }
  };

  const applyLocation = async (resetToDefault: boolean) => {
    const nextPath = resetToDefault ? defaultDir : targetDir.trim();
    if (!nextPath) {
      setErrorMsg("请输入或选择一个有效的目标文件夹路径");
      return;
    }
    setErrorMsg("");
    setFeedback("");
    setSaving(true);
    try {
      const res = await onUpdateStorageLocation({
        data_dir: nextPath,
        migrate_existing: migrateExisting,
        reset_to_default: resetToDefault,
      });
      await onStorageChanged?.(res);
      const summary = res.migrated_existing
        ? `已切换数据目录至 ${res.data_dir}，并迁移 ${res.copied_files} 个文件（${formatBytes(
            res.copied_bytes,
          )}，原目录文件已保留作备份）。`
        : `已切换数据目录至 ${res.data_dir}。`;
      setFeedback(summary);
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card
      title={
        <Space size={8} wrap>
          <span>数据与模型存储位置</span>
          {storage && (
            <Tag color={isCustom ? "blue" : "default"}>
              {isCustom ? "自定义目录" : "默认位置"}
            </Tag>
          )}
        </Space>
      }
    >
      <Space orientation="vertical" size={12} style={{ width: "100%" }}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          用于统一存放会议数据库（<code>meetings.db</code>）、Markdown 归档（<code>data/exports</code>）、配置文件（
          <code>config.yaml</code>）及已下载的离线语音/声纹模型（<code>models/</code>）。
        </Typography.Text>

        <div className="field-block">
          <span className="field-label">目标文件夹路径</span>
          <Space.Compact style={{ width: "100%" }}>
            <Input
              value={targetDir}
              onChange={(e) => setTargetDir(e.target.value)}
              placeholder={
                defaultDir ||
                (currentDir.startsWith("/") ? "例如：~/Documents/MeetingSummaryData" : "例如：D:\\MeetingSummaryData")
              }
              disabled={saving}
            />
            <Button
              icon={<FolderOpenOutlined />}
              loading={browsing}
              disabled={saving}
              onClick={handleBrowse}
            >
              选择文件夹
            </Button>
          </Space.Compact>
          {currentDir && (
            <span className="field-hint">
              当前生效：{currentDir}
              {defaultDir && isCustom ? `（默认：${defaultDir}）` : ""}
            </span>
          )}
        </div>

        <Checkbox
          checked={migrateExisting}
          disabled={saving}
          onChange={(e) => setMigrateExisting(e.target.checked)}
        >
          迁移现有数据与已下载模型到新文件夹（含会议记录、声纹库、API 配置与离线模型，原文件保留作备份）
        </Checkbox>

        <div className="settings-card-actions" style={{ marginTop: 0 }}>
          <Button
            type="primary"
            icon={<SaveOutlined />}
            loading={saving}
            disabled={!targetDir.trim() || targetDir.trim() === currentDir}
            onClick={() => applyLocation(false)}
          >
            {migrateExisting ? "应用并迁移数据" : "应用存储位置"}
          </Button>
          {isCustom && (
            <Button
              icon={<RollbackOutlined />}
              loading={saving}
              onClick={() => applyLocation(true)}
            >
              恢复默认位置
            </Button>
          )}
        </div>

        {feedback && <Alert type="success" showIcon title={feedback} />}
        {errorMsg && <Alert type="error" showIcon title={errorMsg} />}

        {turnAudioStorage && (
          <TurnAudioStorageSection
            controller={turnAudioStorage}
            onNotifySuccess={onNotifySuccess}
          />
        )}
      </Space>
    </Card>
  );
}
