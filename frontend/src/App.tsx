import { Suspense, lazy, useMemo, useState } from "react";

import { AuthScreen } from "./components/AuthScreen";
import { AppInfoDialog } from "./components/AppInfoDialog";
import { AccountSecurity, PasswordRecovery } from "./components/AccountSecurity";
import { TrashWorkspace } from "./components/TrashWorkspace";
import { Sidebar } from "./components/Sidebar";
import { TopBar } from "./components/TopBar";
import { HomeWorkspace } from "./components/HomeWorkspace";
import { OnboardingPanel } from "./components/OnboardingPanel";
import { GuestAccountPanel } from "./components/GuestAccountPanel";
import { useLedgerDialog } from "./hooks/useLedgerDialog";
import { useDecisionWorkspace } from "./hooks/useDecisionWorkspace";
import { useAccountGuard } from "./hooks/useAccountGuard";
import { SessionBoundary } from "./hooks/useSessionBoundary";
import { useAuthSession, SessionResetReason } from "./hooks/useAuthSession";
import { UnsavedChangesProvider, useRequestLeave } from "./hooks/useUnsavedChanges";
import { usePlots } from "./hooks/usePlots";
import { useSeasons } from "./hooks/useSeasons";
import { useTasks } from "./hooks/useTasks";
import { todayIso } from "./lib/date";
import { EconomicsFilters, FeatureKey } from "./types";

const DecisionWorkspace = lazy(() =>
  import("./components/DecisionWorkspace").then((module) => ({ default: module.DecisionWorkspace })),
);
const PlotsWorkspace = lazy(() =>
  import("./components/PlotsWorkspace").then((module) => ({ default: module.PlotsWorkspace })),
);
const LedgerWorkspace = lazy(() =>
  import("./components/LedgerWorkspace").then((module) => ({ default: module.LedgerWorkspace })),
);
const TasksWorkspace = lazy(() =>
  import("./components/TasksWorkspace").then((module) => ({ default: module.TasksWorkspace })),
);
const StatsWorkspace = lazy(() =>
  import("./components/StatsWorkspace").then((module) => ({ default: module.StatsWorkspace })),
);

export default function App() {
  return <SessionBoundary><UnsavedChangesProvider><AppContent /></UnsavedChangesProvider></SessionBoundary>;
}

function AppContent() {
  const requestLeave = useRequestLeave();
  const [error, setError] = useState("");
  const [activeFeature, setActiveFeature] = useState<FeatureKey>("home");
  const [notice, setNotice] = useState("");
  const [workspaceRevision, setWorkspaceRevision] = useState(0);
  const [plotRequest, setPlotRequest] = useState<{ key: number; seasonPlotId?: string }>({ key: 0 });
  const [economicsFilters, setEconomicsFilters] = useState<EconomicsFilters>({ plot_id: "", season_id: "", year: "", data_scope: "real" });
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [infoPanel, setInfoPanel] = useState<"help" | "about" | null>(null);
  const navigate = (feature: FeatureKey) => {
    if (feature === activeFeature) return;
    requestLeave(() => { setActiveFeature(feature); setSidebarOpen(false); setError(""); });
  };
  const {
    health, bootLoading, user, logoutPending, logoutBusy, retryLogout,
    authMode, setAuthMode, authForm, setAuthForm, authBusy, handleAuthSubmit, handleGuestLogin,
    settingsName, setSettingsName, settingsBusy, handleSaveSettings, handleLogout,
    recovering, startRecovery, returnToLogin, acceptGuestUpgrade,
  } = useAuthSession({ onError: setError, onNotice: setNotice, onSessionReset: resetWorkspace });
  const accountId = user?.id ?? null;
  const accountCurrent = useAccountGuard(accountId);
  const plots = usePlots({ accountId, onError: setError });
  const tasks = useTasks({ accountId, onError: setError, onChanged: plots.refresh });
  const seasons = useSeasons({ accountId, onError: setError, onChanged: plots.refresh });
  const { resetDecisionView, invalidateDecision, setSelectedPlotId, setDecisionForm, props: decisionProps } =
    useDecisionWorkspace(plots.items, tasks.create, accountCurrent, setError);
  const { completedTask, setCompletedTask, setQuickEntry, openQuickRecord, openTaskRecord, handleToggleTask, dialog } =
    useLedgerDialog({ plots, tasks, seasons, error, setError, setNotice, setActiveFeature });
  // 定义在两个 hook 之后以使用它们返回的 setter，仅在渲染后的会话回调中调用。
  function resetWorkspace(reason: SessionResetReason) {
    resetDecisionView();
    setSidebarOpen(false);
    setCompletedTask(null);
    setQuickEntry(null);
    if (reason !== "expired") setEconomicsFilters({ plot_id: "", season_id: "", year: "", data_scope: "real" });
    if (reason === "login") {
      setPlotRequest({ key: 0 });
      setWorkspaceRevision(0);
      setActiveFeature("home");
    }
    if (reason === "logout") setInfoPanel(null);
  }
  const taskSummary = useMemo(() => {
    const today = todayIso();
    return {
      open: tasks.items.length,
      dueToday: tasks.items.filter((item) => item.due_on === today).length,
      overdue: tasks.items.filter((item) => item.due_on < today).length,
    };
  }, [tasks.items]);

  function handleFirstStep(step: "plot" | "season" | "record", plotId: string | null) {
    if (step === "record" && plotId) {
      openQuickRecord(plotId);
      return;
    }
    const needsSeason = step === "season" && plotId && !seasons.items.some((season) => season.plot_id === plotId);
    requestLeave(() => {
      setPlotRequest((current) => ({ key: current.key + 1, ...(needsSeason ? { seasonPlotId: plotId } : {}) }));
      setActiveFeature("plots");
    });
  }

  async function handleDemoChanged(loaded: boolean) {
    setPlotRequest({ key: 0 });
    setCompletedTask(null);
    setQuickEntry(null);
    invalidateDecision();
    setSelectedPlotId("");
    setEconomicsFilters({ plot_id: "", season_id: "", year: "", data_scope: loaded ? "demo" : "real" });
    setWorkspaceRevision((current) => current + 1);
    await Promise.all([plots.refresh(), seasons.refresh(), tasks.refresh()]);
  }


  /** 建地块会顺带建出第一茬、删地块会连带删茬，所以地块变更后要刷新茬次列表。 */
  async function withSeasonRefresh<T>(operation: () => Promise<T>): Promise<T> {
    const result = await operation();
    await seasons.refresh();
    return result;
  }

  if (logoutPending) {
    return <div className="app-shell app-shell--auth"><section className="panel" aria-label="退出确认">
      <h2>退出尚未确认</h2>
      <p role="status">当前资料已隐藏，尚未确认服务端会话已退出。刷新或重新打开页面后仍会继续确认。</p>
      {error && <p role="alert">{error}</p>}
      <button className="primary-button" type="button" disabled={logoutBusy || bootLoading} onClick={retryLogout}>{logoutBusy || bootLoading ? "正在确认退出…" : "重试退出"}</button>
    </section></div>;
  }
  if (bootLoading) {
    return <div className="app-loading">正在加载云寻...</div>;
  }
  if (!health) {
    return <div className="app-loading">{error || "后端未连接，请先启动服务。"}</div>;
  }
  if (!user) {
    return (
      <div className="app-shell app-shell--auth">
        {error && <div className="toast-banner">{error}</div>}
        {notice && <p className="panel" role="status">{notice}</p>}
        {recovering ? <PasswordRecovery onReturnToLogin={returnToLogin} /> : <AuthScreen
          mode={authMode} loading={authBusy}
          form={authForm} onModeChange={setAuthMode}
          onChange={(field, value) => setAuthForm((current) => ({ ...current, [field]: value }))}
          onSubmit={handleAuthSubmit} onGuestLogin={() => void handleGuestLogin()}
          onRecovery={startRecovery}
        />}
      </div>
    );
  }

  return (
    <div className="app-shell">
      {error && <div className="toast-banner">{error}</div>}
      <button
        className={sidebarOpen ? "sidebar-backdrop is-visible" : "sidebar-backdrop"}
        type="button"
        aria-label="关闭导航"
        onClick={() => setSidebarOpen(false)}
      />
      <Sidebar
        user={user} activeFeature={activeFeature}
        settingsName={settingsName}
        mobileOpen={sidebarOpen} settingsBusy={settingsBusy}
        onClose={() => setSidebarOpen(false)}
        onFeatureChange={navigate}
        onSettingsNameChange={setSettingsName}
        onOpenHelp={() => setInfoPanel("help")} onOpenAbout={() => setInfoPanel("about")}
        onSaveSettings={() => void handleSaveSettings()}
        onLogout={() => requestLeave(() => { void handleLogout(); })}
      />

      <main className="workspace">
        <TopBar
          health={health} activeFeature={activeFeature}
          taskSummary={taskSummary}
          onOpenNavigation={() => setSidebarOpen(true)}
        />

        {activeFeature === "home" && <section className="panel home-actions home-quick-entry">
          <div><h3>今天的农活</h3><p>完成待办只更新清单，实际农活由你确认记账。</p></div>
          <button className="primary-button" type="button" onClick={() => openQuickRecord()}>记一笔农活</button>
        </section>}
        {user.is_guest && <GuestAccountPanel user={user}
          onSaved={acceptGuestUpgrade}
          onReturnToLogin={(username) => { void handleLogout(username); }} />}
        {activeFeature !== "account" && activeFeature !== "trash" && <OnboardingPanel key={user.id} user={user} plots={plots.items} seasons={seasons.items}
          onStep={handleFirstStep} onNavigate={navigate} onDemoChanged={handleDemoChanged}
          onDemoStats={() => requestLeave(() => { setEconomicsFilters({ plot_id: "", season_id: "", year: "", data_scope: "demo" }); setActiveFeature("stats"); })} />}
        {activeFeature === "account" && !user.is_guest && <AccountSecurity key={user.id} onReturnToLogin={(message) => returnToLogin(user.username, message)} />}
        {notice && <p className="panel" role="status">{notice}</p>}
        {completedTask && <section className="panel completed-task" aria-label="待办完成提示">
          <h3>已完成：{completedTask.title}</h3>
          <p>待办已完成，尚未因此创建农事记录。需要记账时，请核对实际作业后保存。</p>
          <div className="inline-actions"><button className="primary-button" type="button" onClick={() => requestLeave(() => openTaskRecord(completedTask))}>顺便记入台账</button><button className="ghost-button" type="button" onClick={() => setCompletedTask(null)}>暂不记账</button></div>
        </section>}

        {activeFeature === "home" && <HomeWorkspace tasks={tasks.items} plots={plots.items}
          loading={plots.loading || tasks.loading} busy={tasks.busy} onNavigate={navigate}
          onComplete={handleToggleTask} onRecord={openQuickRecord} />}

        {activeFeature === "decision" && (
          <Suspense fallback={<div className="panel panel--loading">正在加载今日农活模块...</div>}>
            <DecisionWorkspace {...decisionProps} />
          </Suspense>
        )}

        {activeFeature === "ledger" && (
          <Suspense fallback={<div className="panel panel--loading">正在加载农事台账...</div>}>
            <LedgerWorkspace
              key={`${user.id}:${workspaceRevision}`}
              plots={plots.items} seasons={seasons.items}
              onError={setError} onRecordsChanged={plots.refresh}
              onQuickTask={tasks.create}
            />
          </Suspense>
        )}

        {activeFeature === "plots" && (
          <Suspense fallback={<div className="panel panel--loading">正在加载地块档案...</div>}>
            <PlotsWorkspace
              key={`${workspaceRevision}:${plotRequest.key}`} initialSeasonPlotId={plotRequest.seasonPlotId}
              plots={plots.items} seasons={seasons.items}
              loading={plots.loading} busy={plots.busy}
              seasonBusy={seasons.busy}
              onCreate={(payload) => withSeasonRefresh(() => plots.create(payload))}
              onUpdate={(plotId, payload) => withSeasonRefresh(() => plots.update(plotId, payload))}
              onRemove={async (plotId, revision) => {
                const result = await withSeasonRefresh(() => plots.remove(plotId, revision));
                if (result !== undefined) {
                  await tasks.refresh();
                  setCompletedTask(null); setQuickEntry(null); invalidateDecision(); setSelectedPlotId("");
                  setEconomicsFilters({ plot_id: "", season_id: "", year: "", data_scope: "real" });
                  setDecisionForm((current) => ({ ...current, crop: "玉米" }));
                  setNotice("地块已移入回收站，茬次、台账和待办完整保留，可从回收站恢复。");
                }
                return result;
              }}
              onCreateSeason={async (payload) => {
                const result = await seasons.create(payload);
                if (result) setPlotRequest((current) => ({ key: current.key }));
                return result;
              }}
              onUpdateSeason={seasons.update}
              onRecord={openQuickRecord}
            />
          </Suspense>
        )}

        {activeFeature === "tasks" && (
          <Suspense fallback={<div className="panel panel--loading">正在加载农事待办...</div>}>
            <TasksWorkspace
              key={workspaceRevision}
              tasks={tasks.items} recentDone={tasks.recentDone}
              plots={plots.items}
              loading={tasks.loading} busy={tasks.busy}
              onCreate={tasks.create} onUpdate={tasks.update}
              onToggle={handleToggleTask}
              onRecord={(task) => requestLeave(() => openTaskRecord(task))}
              onRemove={tasks.remove}
            />
          </Suspense>
        )}

        {activeFeature === "trash" && <TrashWorkspace onChanged={async () => {
          setNotice("");
          setCompletedTask(null); setQuickEntry(null); invalidateDecision(); setSelectedPlotId("");
          setDecisionForm((current) => ({ ...current, crop: "玉米" }));
          setEconomicsFilters({ plot_id: "", season_id: "", year: "", data_scope: "real" });
          await Promise.all([plots.refresh(), seasons.refresh(), tasks.refresh()]);
          setWorkspaceRevision((current) => current + 1);
        }} />}
        {activeFeature === "stats" && (
          <Suspense fallback={<div className="panel panel--loading">正在加载统计面板...</div>}>
            <StatsWorkspace key={workspaceRevision} onError={setError} plots={plots.items} seasons={seasons.items}
              filters={economicsFilters} onFiltersChange={setEconomicsFilters}
              onRecordsChanged={plots.refresh} onQuickTask={tasks.create} />
          </Suspense>
        )}

      </main>

      {dialog}

      {infoPanel && (
        <AppInfoDialog
          page={infoPanel}
          appName={health.app_name} appVersion={health.app_version}
          onClose={() => setInfoPanel(null)}
        />
      )}
    </div>
  );
}
