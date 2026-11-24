import { lazy, Suspense, useRef, useState } from "react";
import { useDialogFocus } from "./useDialogFocus";
import { useRequestLeave } from "./useUnsavedChanges";
import type { usePlots } from "./usePlots";
import type { useTasks } from "./useTasks";
import type { useSeasons } from "./useSeasons";
import type { FarmTask, FeatureKey } from "../types";
import { matchRecordSeason } from "../lib/recordSeason";
import { todayIso } from "../lib/date";
import { LedgerDraft, taskLedgerDraft } from "../lib/taskLedger";
import { newSubmissionId } from "../lib/submission";

const FarmRecordForm = lazy(() =>
  import("../components/FarmRecordForm").then((module) => ({ default: module.FarmRecordForm })),
);

interface DialogOptions {
  plots: ReturnType<typeof usePlots>;
  tasks: ReturnType<typeof useTasks>;
  seasons: ReturnType<typeof useSeasons>;
  error: string;
  setError: (message: string) => void;
  setNotice: (message: string) => void;
  setActiveFeature: (feature: FeatureKey) => void;
}

export function useLedgerDialog({ plots, tasks, seasons, error, setError, setNotice, setActiveFeature }: DialogOptions) {
  const requestLeave = useRequestLeave();
  const [completedTask, setCompletedTask] = useState<FarmTask | null>(null);
  const [quickEntry, setQuickEntry] = useState<{ key: string; draft: LedgerDraft; task?: FarmTask } | null>(null);
  const recordDialog = useRef<HTMLElement>(null);
  useDialogFocus(recordDialog, quickEntry !== null, () => requestLeave(closeQuickEntry));

  async function handleToggleTask(task: FarmTask) {
    const updated = await tasks.toggle(task);
    if (updated?.done) {
      setCompletedTask(updated);
      setNotice("");
    } else if (updated && completedTask?.id === task.id) {
      setCompletedTask(null);
    }
    return updated;
  }

  function openTaskRecord(task: FarmTask) {
    if (!task.done) return;
    setError("");
    setQuickEntry({ key: newSubmissionId(), draft: taskLedgerDraft(task, seasons.items), task });
  }

  function closeQuickEntry() {
    setQuickEntry(null);
    setError("");
  }

  function openQuickRecord(plotId = "", seasonId?: string) {
    setError("");
    setNotice("");
    if (plots.items.length === 0) {
      setActiveFeature("plots");
      setNotice("请先登记地块，再记一笔农活。");
      return;
    }
    const recordDate = todayIso();
    const draftSeasonId = seasonId ?? matchRecordSeason(seasons.items, plotId, recordDate).season?.id;
    const draft: LedgerDraft = {
      plot_id: plotId,
      happened_on: recordDate,
      kind: "施肥",
      detail: "",
      ...(draftSeasonId ? { season_id: draftSeasonId } : {}),
    };
    requestLeave(() => setQuickEntry({ key: newSubmissionId(), draft }));
  }

  const dialog = quickEntry && (
    <div className="dialog-backdrop">
      <section
        ref={recordDialog}
        tabIndex={-1}
        className="record-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="record-dialog-title"
      >
        <h3 id="record-dialog-title">{quickEntry.task ? "从已完成待办记账" : "记一笔农活"}</h3>
        {quickEntry.task && (
          <p>来自「{quickEntry.task.title}」。日期取实际完成日；请核对作业类型、日期和内容。{!quickEntry.task.plot_id && "这条是杂事，请先选择地块。"}取消或保存失败不会重新打开待办。</p>
        )}
        {error && <p className="form-warning" role="alert">{error}</p>}
        {plots.items.length === 0 ? (
          <>
            <p>农事台账需要关联地块，请先登记一块地。</p>
            <button className="primary-button" type="button" onClick={() => { setQuickEntry(null); setActiveFeature("plots"); }}>登记地块</button>
            <button className="ghost-button" type="button" onClick={() => setQuickEntry(null)}>取消记账</button>
          </>
        ) : (
          <Suspense fallback={<p>正在加载记账表单...</p>}>
            <section className="workspace-grid">
              <FarmRecordForm
                key={quickEntry.key}
                compact
                plots={plots.items}
                seasons={seasons.items}
                initialDraft={quickEntry.draft}
                initialSubmissionId={quickEntry.task?.id}
                onError={setError}
                onRecordsChanged={plots.refresh}
                onQuickTask={tasks.create}
                onCancel={closeQuickEntry}
                onSaved={() => {
                  setQuickEntry(null);
                  setCompletedTask(null);
                  setNotice("已记入台账，可到统计面板查看收支。");
                }}
              />
            </section>
          </Suspense>
        )}
      </section>
    </div>
  );

  return { completedTask, setCompletedTask, setQuickEntry, openQuickRecord, openTaskRecord, handleToggleTask, dialog };
}
