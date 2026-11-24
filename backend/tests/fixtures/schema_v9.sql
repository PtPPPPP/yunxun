CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL, display_name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE auth_tokens (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );
CREATE INDEX idx_auth_tokens_expires_at ON auth_tokens(expires_at);
CREATE TABLE tool_records (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('vision','decision')),
            crop TEXT NOT NULL,
            payload TEXT,
            result TEXT NOT NULL,
            mode TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
CREATE INDEX idx_tool_records_user_kind_created ON tool_records(user_id, kind, created_at DESC, id DESC);
CREATE TABLE plots (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            area_mu REAL NOT NULL,
            soil_type TEXT NOT NULL,
            irrigation TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
CREATE INDEX idx_plots_user_updated ON plots(user_id, updated_at DESC, id DESC);
CREATE TABLE farm_records (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            plot_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            happened_on TEXT NOT NULL,
            crop TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            quantity TEXT NOT NULL DEFAULT '',
            cost REAL,
            created_at TEXT NOT NULL, material TEXT, safe_days INTEGER, yield_kg REAL, unit_price REAL, season_id TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(plot_id) REFERENCES plots(id) ON DELETE CASCADE
        );
CREATE INDEX idx_farm_records_user_plot_date ON farm_records(user_id, plot_id, happened_on DESC, id DESC);
CREATE TABLE farm_tasks (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            plot_id TEXT,
            title TEXT NOT NULL,
            due_on TEXT NOT NULL,
            done_at TEXT,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(plot_id) REFERENCES plots(id) ON DELETE CASCADE
        );
CREATE INDEX idx_farm_tasks_user_due ON farm_tasks(user_id, done_at, due_on, id);
CREATE TABLE plot_seasons (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            plot_id TEXT NOT NULL,
            crop TEXT NOT NULL,
            started_on TEXT,
            ended_on TEXT,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(plot_id) REFERENCES plots(id) ON DELETE CASCADE
        );
CREATE INDEX idx_plot_seasons_user_plot_started ON plot_seasons(user_id, plot_id, started_on DESC, id DESC);
CREATE UNIQUE INDEX idx_plot_seasons_one_active ON plot_seasons(plot_id) WHERE ended_on IS NULL;
CREATE INDEX idx_farm_records_season_created ON farm_records(season_id, happened_on DESC, id DESC);
