CREATE TABLE controls(mode TEXT NOT NULL,revision INTEGER NOT NULL,epoch INTEGER NOT NULL);
INSERT INTO controls VALUES ('running',1,1);
CREATE TABLE profiles(id TEXT PRIMARY KEY,profile TEXT NOT NULL,active INTEGER NOT NULL,revision INTEGER UNIQUE,ts REAL);
CREATE UNIQUE INDEX current_profile ON profiles(active) WHERE active=1;
CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT,type TEXT,data TEXT,ts REAL,actor TEXT);
CREATE TABLE requests(id TEXT PRIMARY KEY,signature TEXT,response TEXT);
CREATE TABLE sessions(id TEXT PRIMARY KEY,ts REAL,tone TEXT);
CREATE TABLE turns(id TEXT PRIMARY KEY,session TEXT REFERENCES sessions,role TEXT,text TEXT,status TEXT,ts REAL,source TEXT,refs TEXT DEFAULT '[]');
CREATE INDEX history ON turns(session,ts);
CREATE TABLE intentions(id TEXT PRIMARY KEY,title TEXT,reason TEXT,goal_key TEXT,priority INTEGER,status TEXT,revision INTEGER DEFAULT 1,
 refs TEXT,scope TEXT DEFAULT 'local',completion TEXT,state TEXT,ts REAL,updated REAL,
 attempts INTEGER DEFAULT 0,steps INTEGER DEFAULT 0,tools INTEGER DEFAULT 0,tokens INTEGER DEFAULT 0,seconds REAL DEFAULT 0,error TEXT,previous TEXT);
CREATE UNIQUE INDEX active_goal ON intentions(scope,goal_key) WHERE status NOT IN ('completed','cancelled','archived');
CREATE TABLE dependencies(child TEXT REFERENCES intentions,parent TEXT REFERENCES intentions,PRIMARY KEY(child,parent));
CREATE TABLE tasks(id TEXT PRIMARY KEY,intention TEXT REFERENCES intentions,kind TEXT,payload TEXT,priority INTEGER,status TEXT,ts REAL,due REAL,
 attempts INTEGER DEFAULT 0,errors INTEGER DEFAULT 0,revision INTEGER DEFAULT 0,token TEXT,expires REAL,epoch INTEGER,started REAL,error TEXT);
CREATE INDEX dispatch ON tasks(status,kind,priority,due);
CREATE TABLE checkpoints(id TEXT PRIMARY KEY,task TEXT REFERENCES tasks,revision INTEGER,intention TEXT,ts REAL,decision TEXT,refs TEXT,UNIQUE(task,revision));
CREATE TABLE daily(day TEXT PRIMARY KEY,tokens INTEGER DEFAULT 0);
CREATE TABLE runs(id TEXT PRIMARY KEY,task TEXT REFERENCES tasks,revision INTEGER,role TEXT,model TEXT,ts REAL,status TEXT,route TEXT,day TEXT,reserved INTEGER,usage TEXT,elapsed REAL,error TEXT);
CREATE TABLE actions(id TEXT PRIMARY KEY,task TEXT REFERENCES tasks,tool TEXT,status TEXT,ts REAL,refs TEXT,result TEXT,elapsed REAL);
CREATE TABLE findings(id TEXT PRIMARY KEY,intention TEXT REFERENCES intentions,conclusion TEXT,refs TEXT,uncertainty TEXT,kind TEXT,ts REAL,signature TEXT,UNIQUE(intention,signature));
CREATE TABLE reviews(id TEXT PRIMARY KEY,intention TEXT REFERENCES intentions,defect TEXT,change TEXT,refs TEXT,ts REAL);
CREATE TABLE deliveries(id TEXT PRIMARY KEY,intention TEXT UNIQUE REFERENCES intentions,text TEXT,refs TEXT,status TEXT,ts REAL); 
PRAGMA user_version=1;
