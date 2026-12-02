// Command updater keeps a Docker Compose checkout of QTHClock (or DX Hunter)
// up to date.
//
// It runs as its own small container next to QTHClock with the Docker socket
// and the git checkout mounted. It does exactly one job, on request from
// QTHClock: fast-forward the checkout to origin's branch, rebuild and restart
// the qthclock service, wait for its health check, and roll back to the
// previous commit if the new one doesn't come up healthy.
//
// It is reachable only on the Compose project's network (no published port)
// and every request needs the token it writes to the shared token file.
package main

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io/fs"
	"log"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
)

type change struct {
	SHA     string `json:"sha"`
	Subject string `json:"subject"`
	When    string `json:"when"`
}

// Status is what QTHClock shows in its "Update available" dialog.
type Status struct {
	Current   string   `json:"current"`
	Latest    string   `json:"latest"`
	Behind    int      `json:"behind"`
	Changes   []change `json:"changes"`
	State     string   `json:"state"` // idle | checking | updating | done | failed | rolled_back
	Step      string   `json:"step,omitempty"`
	Error     string   `json:"error,omitempty"`
	CheckedAt int64    `json:"checkedAt"`
	// Note explains an update offered for a reason other than new commits,
	// e.g. the running version was built by hand and can't be identified.
	Note string   `json:"note,omitempty"`
	Log  []string `json:"log,omitempty"`
}

type updater struct {
	repo, branch, service, project string
	app                            string // name shown in messages
	token                          string
	run                            func(ctx context.Context, asRepoOwner bool, name string, args ...string) (string, error)
	// running returns the commit the app's running container was built
	// from ("" if unknown). It is what counts, not the checkout: the folder
	// can be pulled without the app being rebuilt.
	running func(ctx context.Context) string
	built   string // tests only

	mu  sync.Mutex
	st  Status
	job sync.Mutex // one check or update at a time
}

func main() {
	u := &updater{
		repo:    env("UPDATER_REPO", "/repo"),
		branch:  env("UPDATER_BRANCH", "main"),
		service: env("UPDATER_SERVICE", "qthclock"),
		project: env("COMPOSE_PROJECT_NAME", "qthclock"),
		app:     env("UPDATER_APP_NAME", "QTHClock"),
		st:      Status{State: "idle"},
	}
	u.run = u.exec
	u.running = u.runningRevision
	tok, err := writeToken(env("UPDATER_TOKEN_FILE", "/run/updater/token"))
	if err != nil {
		log.Fatalf("updater: token: %v", err)
	}
	u.token = tok
	// Root in the container (for the Docker socket) would leave root-owned
	// files in your checkout; git runs as the checkout's owner instead, and
	// is told the checkout is safe to use.
	// Same HOME as every later command (see exec), or git never reads it.
	cfg := exec.Command("git", "config", "--global", "--add", "safe.directory", u.repo)
	cfg.Env = append(os.Environ(), "HOME=/tmp")
	cfg.Run()

	go func() {
		every, _ := time.ParseDuration(env("UPDATER_CHECK_EVERY", "1h"))
		for {
			if u.job.TryLock() { // skip while an update is running
				u.check(context.Background())
				u.job.Unlock()
			}
			time.Sleep(max(every, 10*time.Minute))
		}
	}()

	mux := http.NewServeMux()
	mux.HandleFunc("GET /status", u.auth(func(w http.ResponseWriter, r *http.Request) { writeJSON(w, u.status()) }))
	mux.HandleFunc("POST /check", u.auth(func(w http.ResponseWriter, r *http.Request) {
		if u.job.TryLock() {
			u.check(r.Context())
			u.job.Unlock()
		}
		writeJSON(w, u.status())
	}))
	mux.HandleFunc("POST /update", u.auth(func(w http.ResponseWriter, r *http.Request) {
		if !u.job.TryLock() {
			http.Error(w, "an update or check is already running", http.StatusConflict)
			return
		}
		u.set(func(s *Status) { s.State, s.Error, s.Step, s.Log = "updating", "", "Starting", nil })
		go func() { defer u.job.Unlock(); u.update(context.Background()) }()
		writeJSON(w, u.status())
	}))
	addr := env("UPDATER_LISTEN", ":9300")
	log.Printf("updater: watching %s (%s) for service %q, listening on %s", u.repo, u.branch, u.service, addr)
	log.Fatal(http.ListenAndServe(addr, mux))
}

func env(k, def string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return def
}

func writeToken(path string) (string, error) {
	b := make([]byte, 24)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	tok := hex.EncodeToString(b)
	if err := os.WriteFile(path, []byte(tok), 0o644); err != nil {
		return "", err
	}
	return tok, nil
}

func (u *updater) auth(h http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		got := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
		if subtle.ConstantTimeCompare([]byte(got), []byte(u.token)) != 1 {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		h(w, r)
	}
}

func writeJSON(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(v)
}

func (u *updater) status() Status {
	u.mu.Lock()
	defer u.mu.Unlock()
	s := u.st
	s.Changes = append([]change(nil), u.st.Changes...)
	s.Log = append([]string(nil), u.st.Log...)
	return s
}

func (u *updater) set(f func(*Status)) {
	u.mu.Lock()
	f(&u.st)
	u.mu.Unlock()
}

func (u *updater) logf(format string, a ...any) {
	line := time.Now().UTC().Format("15:04:05 ") + fmt.Sprintf(format, a...)
	log.Print("updater: " + line)
	u.set(func(s *Status) {
		s.Log = append(s.Log, line)
		if len(s.Log) > 80 {
			s.Log = s.Log[len(s.Log)-80:]
		}
	})
}

// exec runs a command in the checkout. git runs as the checkout's owner.
func (u *updater) exec(ctx context.Context, asRepoOwner bool, name string, args ...string) (string, error) {
	cmd := exec.CommandContext(ctx, name, args...)
	cmd.Dir = u.repo
	cmd.Env = append(os.Environ(), "HOME=/tmp", "GIT_TERMINAL_PROMPT=0")
	if asRepoOwner {
		if fi, err := os.Stat(u.repo); err == nil {
			if st, ok := fi.Sys().(*syscall.Stat_t); ok && os.Geteuid() == 0 && st.Uid != 0 {
				cmd.SysProcAttr = &syscall.SysProcAttr{Credential: &syscall.Credential{Uid: st.Uid, Gid: st.Gid}}
			}
		}
	}
	out, err := cmd.CombinedOutput()
	return strings.TrimSpace(string(out)), err
}

func (u *updater) git(ctx context.Context, args ...string) (string, error) {
	out, err := u.run(ctx, true, "git", args...)
	if err != nil {
		return out, fmt.Errorf("git %s: %v: %s", args[0], err, lastLine(out))
	}
	return out, nil
}

func lastLine(s string) string {
	s = strings.TrimSpace(s)
	if i := strings.LastIndex(s, "\n"); i >= 0 {
		return s[i+1:]
	}
	return s
}

// check fetches and compares the checkout with origin.
func (u *updater) check(ctx context.Context) {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	err := func() error {
		u.fixOwnership()
		if _, err := u.git(ctx, "fetch", "--quiet", "origin", u.branch); err != nil {
			return explain(err)
		}
		cur, err := u.git(ctx, "rev-parse", "--short=10", "HEAD")
		if err != nil {
			return err
		}
		latest, err := u.git(ctx, "rev-parse", "--short=10", "origin/"+u.branch)
		if err != nil {
			return err
		}
		// Compare what is actually running, when it can be identified.
		base, note := "HEAD", ""
		if rev := u.running(ctx); rev != "" {
			if _, err := u.git(ctx, "cat-file", "-e", rev+"^{commit}"); err == nil {
				base = rev
				cur = rev[:min(10, len(rev))]
			}
		} else {
			note = "The running " + u.app + " wasn't built by the updater, so it can't tell which version it is. Updating rebuilds it from the latest code."
		}
		out, err := u.git(ctx, "log", "--no-merges", "--format=%h%x09%cr%x09%s", "-n", "30", base+"..origin/"+u.branch)
		if err != nil {
			return err
		}
		var changes []change
		for _, l := range strings.Split(out, "\n") {
			if p := strings.SplitN(l, "\t", 3); len(p) == 3 {
				changes = append(changes, change{SHA: p[0], When: p[1], Subject: p[2]})
			}
		}
		n, _ := u.git(ctx, "rev-list", "--count", base+"..origin/"+u.branch)
		behind := 0
		fmt.Sscan(n, &behind)
		if note != "" && behind == 0 {
			behind = 1 // offer the rebuild that will identify it
		} else if note != "" {
			note = ""
		}
		u.set(func(s *Status) {
			s.Current, s.Latest, s.Behind, s.Changes, s.Note = cur, latest, behind, changes, note
			s.CheckedAt = time.Now().UnixMilli()
			if s.State == "error" {
				s.State, s.Error = "idle", ""
			}
		})
		return nil
	}()
	if err != nil {
		u.logf("check failed: %v", err)
		u.set(func(s *Status) {
			if s.State == "idle" || s.State == "checking" {
				s.State, s.Error = "error", err.Error()
			}
			s.CheckedAt = time.Now().UnixMilli()
		})
	}
}

// update fast-forwards, rebuilds, waits for health, and rolls back on failure.
func (u *updater) update(ctx context.Context) {
	ctx, cancel := context.WithTimeout(ctx, 20*time.Minute)
	defer cancel()
	u.set(func(s *Status) { s.State, s.Error, s.Log = "updating", "", nil })
	step := func(name string) {
		u.set(func(s *Status) { s.Step = name })
		u.logf("%s", name)
	}
	fail := func(state string, err error) {
		u.logf("%s: %v", state, err)
		u.set(func(s *Status) { s.State, s.Error, s.Step = state, err.Error(), "" })
	}

	step("Checking your checkout")
	u.fixOwnership()
	if dirty, err := u.git(ctx, "status", "--porcelain", "--untracked-files=no"); err != nil {
		fail("failed", err)
		return
	} else if dirty != "" {
		fail("failed", fmt.Errorf("files in the %s folder were edited by hand; update with git yourself", u.app))
		return
	}
	prev, err := u.git(ctx, "rev-parse", "HEAD")
	if err != nil {
		fail("failed", err)
		return
	}
	step("Downloading the new version")
	if _, err := u.git(ctx, "pull", "--ff-only", "--quiet", "origin", u.branch); err != nil {
		fail("failed", explain(err))
		return
	}
	next, _ := u.git(ctx, "rev-parse", "--short=10", "HEAD")
	step("Rebuilding and restarting " + u.app + " (" + next + ")")
	if err := u.compose(ctx); err != nil {
		u.logf("new version failed: %v", err)
		step("New version didn't start; going back to the previous one")
		if _, rerr := u.git(ctx, "reset", "--hard", "--quiet", prev); rerr != nil {
			fail("failed", fmt.Errorf("%v; and rolling back failed: %v", err, rerr))
			return
		}
		if rerr := u.compose(ctx); rerr != nil {
			fail("failed", fmt.Errorf("%v; and the previous version also failed to start: %v", err, rerr))
			return
		}
		fail("rolled_back", fmt.Errorf("the new version didn't pass its health check, so the previous one is running again: %v", err))
		u.check(ctx)
		return
	}
	u.set(func(s *Status) { s.State, s.Step = "done", "" })
	u.logf("updated to %s", next)
	u.check(ctx)
	u.set(func(s *Status) { s.State = "done" })
	// If this update changed the updater itself, replace it too, so fixes
	// to the updater don't need a command on the server.
	if out, _ := u.git(ctx, "diff", "--name-only", prev, "HEAD", "--", "updater/"); strings.TrimSpace(out) != "" {
		u.replaceSelf(ctx)
	}
}

// fixOwnership gives files in the checkout back to its owner. Running
// git with sudo in the folder (easy to do, since the docker commands need
// sudo) leaves root-owned files in .git; git, which the updater runs as the
// folder's owner, then can't write there ("unpack-objects failed").
func (u *updater) fixOwnership() {
	if os.Geteuid() != 0 {
		return
	}
	fi, err := os.Stat(u.repo)
	if err != nil {
		return
	}
	owner, ok := fi.Sys().(*syscall.Stat_t)
	if !ok || owner.Uid == 0 {
		return // a root-owned folder: git runs as root and can write anywhere
	}
	fixed := 0
	filepath.WalkDir(u.repo, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		info, err := d.Info()
		if err != nil {
			return nil
		}
		if st, ok := info.Sys().(*syscall.Stat_t); ok && st.Uid != owner.Uid {
			if os.Lchown(p, int(owner.Uid), int(owner.Gid)) == nil {
				fixed++
			}
		}
		return nil
	})
	if fixed > 0 {
		u.logf("gave %d files in the %s folder back to its owner (git was probably run with sudo there)", fixed, u.app)
	}
}

// explain adds a plain-language hint to git errors people actually hit.
func explain(err error) error {
	m := err.Error()
	switch {
	case strings.Contains(m, "unpack-objects failed"), strings.Contains(m, "Permission denied"),
		strings.Contains(m, "insufficient permission"):
		return fmt.Errorf("can't write to the folder's git data (files owned by another user?): %v", err)
	case strings.Contains(m, "Could not resolve host"), strings.Contains(m, "unable to access"):
		return fmt.Errorf("can't reach GitHub: %v", err)
	}
	return err
}

// replaceSelf rebuilds the updater's image and has a short-lived helper
// container recreate the updater (a container can't recreate itself: it
// would stop before starting its replacement). The helper mounts the
// checkout at its path on the host, so compose resolves "." correctly.
func (u *updater) replaceSelf(ctx context.Context) {
	self, _ := os.Hostname() // Docker sets it to the container ID
	host, err := u.run(ctx, false, "docker", "inspect", "--format",
		`{{range .Mounts}}{{if eq .Destination "`+u.repo+`"}}{{.Source}}{{end}}{{end}}`, self)
	image, err2 := u.run(ctx, false, "docker", "inspect", "--format", "{{.Config.Image}}", self)
	if err != nil || err2 != nil || strings.TrimSpace(host) == "" || strings.TrimSpace(image) == "" {
		u.logf("updater changed, but couldn't find how it was started; restart it with: docker compose up -d --build updater")
		return
	}
	host, image = strings.TrimSpace(host), strings.TrimSpace(image)
	if out, err := u.run(ctx, false, "docker", "compose", "-p", u.project, "build", "updater"); err != nil {
		u.logf("rebuilding the updater failed: %v: %s", err, lastLine(out))
		return
	}
	u.logf("updater changed in this update; replacing it")
	if out, err := u.run(ctx, false, "docker", "run", "-d", "--rm",
		"-v", "/var/run/docker.sock:/var/run/docker.sock", "-v", host+":"+host, "-w", host,
		"--entrypoint", "docker", image,
		"compose", "-p", u.project, "up", "-d", "--no-deps", "--force-recreate", "updater"); err != nil {
		u.logf("replacing the updater failed: %v: %s", err, lastLine(out))
	}
}

// runningRevision reads the commit stamped on the running container's image
// (the org.opencontainers.image.revision label, set by compose below).
func (u *updater) runningRevision(ctx context.Context) string {
	id, err := u.run(ctx, false, "docker", "compose", "-p", u.project, "ps", "-q", u.service)
	if err != nil || id == "" {
		return ""
	}
	id = strings.Fields(id)[0]
	rev, err := u.run(ctx, false, "docker", "inspect", "--format",
		`{{index .Config.Labels "org.opencontainers.image.revision"}}`, id)
	if err != nil || len(strings.TrimSpace(rev)) < 7 {
		return ""
	}
	return strings.TrimSpace(rev)
}

func (u *updater) compose(ctx context.Context) error {
	rev, err := u.git(ctx, "rev-parse", "HEAD")
	if err != nil {
		return err
	}
	// APP_REVISION goes into the image's revision label (see compose.yaml).
	out, err := u.run(ctx, false, "env", "APP_REVISION="+rev, "docker", "compose", "-p", u.project, "up", "-d", "--build",
		"--no-deps", "--wait", "--wait-timeout", "180", u.service)
	for _, l := range strings.Split(out, "\n") {
		if l = strings.TrimSpace(l); l != "" {
			u.logf("  %s", l)
		}
	}
	if err != nil {
		return fmt.Errorf("docker compose: %v: %s", err, lastLine(out))
	}
	return nil
}
