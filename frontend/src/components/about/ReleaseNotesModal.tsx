import { Modal, Spin } from "antd";
import type { ReleaseNotesPayload } from "../../types/update";
import { MarkdownView } from "../common/MarkdownView";

interface ReleaseNotesModalProps {
  open: boolean;
  loading: boolean;
  notes: ReleaseNotesPayload | null;
  onClose: () => void;
}

export function ReleaseNotesModal({ open, loading, notes, onClose }: ReleaseNotesModalProps) {
  return (
    <Modal
      open={open}
      title={notes?.version ? `更新日志（当前 v${notes.version}）` : "更新日志"}
      onCancel={onClose}
      footer={null}
      width={720}
    >
      {loading ? (
        <div className="update-center">
          <Spin />
        </div>
      ) : (
        <div className="release-notes-body">
          <MarkdownView markdown={notes?.content?.trim() ? notes.content : "暂无更新日志"} />
        </div>
      )}
    </Modal>
  );
}
