import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Alert, Button } from "@/components/ui";
import { Modal } from "@/components/Modal";
import { errorMessage } from "@/lib/errors";

/** "Are you sure?" before an action that one stray tap should not do (task 401: deactivating a user, starting a count). */
export function ConfirmDialog({
  title,
  children,
  confirm,
  danger,
  pending,
  error,
  onConfirm,
  onClose,
}: {
  title: string;
  children: ReactNode;
  confirm: string;
  danger?: boolean;
  pending?: boolean;
  error?: unknown;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Modal title={title} onClose={onClose}>
      <div className="text-sm text-zinc-700">{children}</div>
      {error ? (
        <div className="mt-3">
          <Alert>{errorMessage(error, t)}</Alert>
        </div>
      ) : null}
      <div className="mt-5 flex gap-2">
        <Button variant={danger ? "danger" : "primary"} disabled={pending} onClick={onConfirm}>
          {confirm}
        </Button>
        <Button variant="secondary" onClick={onClose}>
          {t("common.cancel")}
        </Button>
      </div>
    </Modal>
  );
}
