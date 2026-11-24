import { useCallback, useRef, useState } from "react";
import { useAsyncGuard } from "./useAsyncGuard";
import type { useTasks } from "./useTasks";
import { api, getErrorMessage } from "../lib/api";
import { todayIso } from "../lib/date";
import type { Plot } from "../types";

const defaultDecisionForm = { crop: "玉米", stage: "快速生长期", rainProb: 55, soilMoisture: 42, temperature: 24.5 };

type DecisionAdvice = {
  input: typeof defaultDecisionForm;
  plotId: string;
  plotName: string;
  reply: string;
  saved: boolean;
};

export function useDecisionWorkspace(plots: Plot[], createTask: ReturnType<typeof useTasks>["create"],
  accountCurrent: () => boolean, setError: (message: string) => void) {
  const [decisionForm, setDecisionForm] = useState(defaultDecisionForm);
  const [decisionResult, setDecisionResult] = useState<DecisionAdvice | null>(null);
  const decisionResultRef = useRef<DecisionAdvice | null>(null);
  const decisionVersion = useRef(0);
  const generatingVersion = useRef<number | null>(null);
  const [decisionBusy, setDecisionBusy] = useState(false);
  const adviceSaveAction = useAsyncGuard();
  const updateDecisionResult = useCallback((result: DecisionAdvice | null) => {
    decisionResultRef.current = result;
    setDecisionResult(result);
  }, []);
  const invalidateDecision = useCallback(() => {
    // 输入即使改回原值也换版，不能让旧请求重新激活建议。
    ++decisionVersion.current;
    updateDecisionResult(null);
    setDecisionBusy(false);
  }, [updateDecisionResult]);
  const [selectedPlotId, setSelectedPlotId] = useState("");
  const resetDecisionView = useCallback(() => {
    setDecisionForm(defaultDecisionForm);
    invalidateDecision();
    setSelectedPlotId("");
  }, [invalidateDecision]);

  async function handleSaveAdviceAsTask() {
    // 标题、地块和内容始终从同一次生成的快照读取。
    const advice = decisionResultRef.current;
    if (!advice || advice.saved || !accountCurrent()) return;
    await adviceSaveAction.run(async () => {
      const created = await createTask({
        plot_id: advice.plotId || null,
        title: `${advice.input.crop}：按今日建议安排农活`,
        due_on: todayIso(),
        notes: `生成时地块：${advice.plotName || "未关联地块"}\n${advice.reply}`.slice(0, 1000),
      });
      if (!accountCurrent() || decisionResultRef.current !== advice) return;
      if (created) updateDecisionResult({ ...advice, saved: true });
    });
  }

  function handleDecisionChange(field: keyof typeof defaultDecisionForm, value: string | number) {
    if (adviceSaveAction.isRunning() || decisionForm[field] === value) return;
    invalidateDecision();
    setError("");
    setDecisionForm((current) => ({ ...current, [field]: value }));
  }

  function handleDecisionPlotChange(plotId: string) {
    if (adviceSaveAction.isRunning() || selectedPlotId === plotId) return;
    invalidateDecision();
    setError("");
    setSelectedPlotId(plotId);
    const plot = plots.find((item) => item.id === plotId);
    if (plot) setDecisionForm((current) => ({ ...current, crop: plot.crop }));
  }

  async function handleDecisionSubmit() {
    // 同版本重复点击忽略；改过输入后允许新版本先完成。
    if (!accountCurrent() || adviceSaveAction.isRunning() || generatingVersion.current === decisionVersion.current) return;
    const version = ++decisionVersion.current;
    generatingVersion.current = version;
    const input = { ...decisionForm };
    const plotId = selectedPlotId;
    const plotName = plots.find((item) => item.id === plotId)?.name ?? "";
    updateDecisionResult(null);
    setDecisionBusy(true);
    setError("");
    const current = () => accountCurrent() && decisionVersion.current === version;
    try {
      const response = await api.post<{ success: true; reply: string }>("/api/decision", {
        crop: input.crop,
        stage: input.stage,
        rain_prob: input.rainProb,
        soil_moisture: input.soilMoisture,
        temperature: input.temperature,
      });
      if (!current()) return;
      updateDecisionResult({ input, plotId, plotName, reply: response.data.reply, saved: false });
      setError("");
    } catch (requestError) {
      if (current()) setError(getErrorMessage(requestError));
    } finally {
      if (current()) setDecisionBusy(false);
      if (generatingVersion.current === version) generatingVersion.current = null;
    }
  }

  return {
    resetDecisionView, invalidateDecision, setSelectedPlotId, setDecisionForm,
    props: {
      ...decisionForm, plots, selectedPlotId,
      result: decisionResult?.reply ?? "",
      resultContext: decisionResult ? `生成时地块：${decisionResult.plotName || "未关联地块"}；作物：${decisionResult.input.crop}；生长期：${decisionResult.input.stage}` : "",
      busy: decisionBusy, saving: adviceSaveAction.busy, adviceSaved: decisionResult?.saved ?? false,
      onChange: handleDecisionChange, onPlotChange: handleDecisionPlotChange,
      onSubmit: () => void handleDecisionSubmit(), onSaveAdviceAsTask: () => void handleSaveAdviceAsTask(),
    },
  };
}
