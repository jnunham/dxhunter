package main

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
)

func sh(t *testing.T, dir string, args ...string) string {
	if t != nil {
		t.Helper()
	}
	cmd := exec.Command("git", args...)
	cmd.Dir = dir
	cmd.Env = append(os.Environ(), "GIT_AUTHOR_NAME=t", "GIT_AUTHOR_EMAIL=t@x", "GIT_COMMITTER_NAME=t", "GIT_COMMITTER_EMAIL=t@x")
	out, err := cmd.CombinedOutput()
	if err != nil {
		if t == nil {
			panic(string(out))
		}
		t.Fatalf("git %v: %v %s", args, err, out)
	}
	return strings.TrimSpace(string(out))
}

// repoPair makes an "origin" repo with one commit and a clone of it.
func repoPair(t *testing.T) (origin, clone string) {
	root := t.TempDir()
	origin, clone = filepath.Join(root, "origin"), filepath.Join(root, "clone")
	os.Mkdir(origin, 0o755)
	sh(t, origin, "init", "-q", "-b", "main")
	os.WriteFile(filepath.Join(origin, "a.txt"), []byte("1"), 0o644)
	sh(t, origin, "add", ".")
	sh(t, origin, "commit", "-q", "-m", "first")
	sh(t, root, "clone", "-q", origin, clone)
	return
}

func commit(t *testing.T, dir, msg string) {
	os.WriteFile(filepath.Join(dir, "a.txt"), []byte(msg), 0o644)
	sh(t, dir, "commit", "-q", "-am", msg)
}

func newTest(clone string, compose func() error) *updater {
	u := &updater{repo: clone, branch: "main", service: "qthclock", project: "qthclock", token: "tok", st: Status{State: "idle"}}
	u.run = func(ctx context.Context, owner bool, name string, args ...string) (string, error) {
		if name == "env" && len(args) > 1 && args[1] == "docker" {
			// The rebuild: remember which commit it stamped on the image.
			if err := compose(); err != nil {
				return "failed", err
			}
			u.built = strings.TrimPrefix(args[0], "APP_REVISION=")
			return "built", nil
		}
		return u.exec(ctx, owner, name, args...)
	}
	// Running = the last build; at first the checkout's commit.
	u.built = sh(nil, clone, "rev-parse", "HEAD")
	u.running = func(context.Context) string { return u.built }
	return u
}

func TestCheckAndUpdate(t *testing.T) {
	origin, clone := repoPair(t)
	u := newTest(clone, func() error { return nil })
	u.check(context.Background())
	if s := u.status(); s.Behind != 0 || s.State != "idle" {
		t.Fatalf("fresh: %+v", s)
	}
	commit(t, origin, "Add DX Hunter panel")
	commit(t, origin, "Fix clock")
	u.check(context.Background())
	s := u.status()
	if s.Behind != 2 || len(s.Changes) != 2 || s.Changes[0].Subject != "Fix clock" {
		t.Fatalf("behind: %+v", s)
	}
	u.update(context.Background())
	s = u.status()
	if s.State != "done" || s.Behind != 0 || sh(t, clone, "rev-parse", "HEAD") != sh(t, origin, "rev-parse", "HEAD") {
		t.Fatalf("after update: %+v", s)
	}
}

func TestRollbackWhenNewVersionUnhealthy(t *testing.T) {
	origin, clone := repoPair(t)
	before := sh(t, clone, "rev-parse", "HEAD")
	calls := 0
	u := newTest(clone, func() error {
		calls++
		if calls == 1 {
			return errors.New("container qthclock is unhealthy")
		}
		return nil
	})
	commit(t, origin, "Broken release")
	u.update(context.Background())
	s := u.status()
	if s.State != "rolled_back" || calls != 2 || sh(t, clone, "rev-parse", "HEAD") != before || s.Behind != 1 {
		t.Fatalf("rollback: calls=%d %+v", calls, s)
	}
}

func TestRefusesEditedCheckout(t *testing.T) {
	origin, clone := repoPair(t)
	commit(t, origin, "new")
	os.WriteFile(filepath.Join(clone, "a.txt"), []byte("local edit"), 0o644)
	u := newTest(clone, func() error { t.Fatal("must not rebuild"); return nil })
	u.update(context.Background())
	if s := u.status(); s.State != "failed" || !strings.Contains(s.Error, "edited") {
		t.Fatalf("dirty: %+v", s)
	}
}

func TestTokenRequired(t *testing.T) {
	u := &updater{token: "tok", st: Status{State: "idle"}}
	h := u.auth(func(w http.ResponseWriter, r *http.Request) { writeJSON(w, u.status()) })
	for _, tc := range []struct {
		hdr  string
		code int
	}{{"", 401}, {"Bearer nope", 401}, {"Bearer tok", 200}} {
		r := httptest.NewRequest("GET", "/status", nil)
		if tc.hdr != "" {
			r.Header.Set("Authorization", tc.hdr)
		}
		w := httptest.NewRecorder()
		h(w, r)
		if w.Code != tc.code {
			t.Errorf("%q: got %d want %d", tc.hdr, w.Code, tc.code)
		}
	}
}

// The folder was pulled by hand but the app wasn't rebuilt: the checkout
// matches GitHub, yet an update is still due.
func TestPulledButNotRebuilt(t *testing.T) {
	origin, clone := repoPair(t)
	u := newTest(clone, func() error { return nil })
	commit(t, origin, "New feature")
	sh(t, clone, "pull", "-q", "--ff-only")
	u.check(context.Background())
	if s := u.status(); s.Behind != 1 || len(s.Changes) != 1 || s.Changes[0].Subject != "New feature" {
		t.Fatalf("pulled, not rebuilt: %+v", s)
	}
	u.update(context.Background())
	if s := u.status(); s.State != "done" || s.Behind != 0 {
		t.Fatalf("after rebuild: %+v", s)
	}
}

// Built by hand (no revision label): offer one rebuild, with a note.
func TestUnknownRunningVersion(t *testing.T) {
	_, clone := repoPair(t)
	u := newTest(clone, func() error { return nil })
	u.built = ""
	u.check(context.Background())
	if s := u.status(); s.Behind != 1 || s.Note == "" {
		t.Fatalf("unknown running version: %+v", s)
	}
	u.update(context.Background())
	if s := u.status(); s.Behind != 0 || s.Note != "" {
		t.Fatalf("after rebuild: %+v", s)
	}
}

// git run with sudo in the folder leaves root-owned files; the updater
// gives them back to the folder's owner so its git can write again.
func TestFixOwnership(t *testing.T) {
	if os.Geteuid() != 0 {
		t.Skip("needs root, like the updater container")
	}
	_, clone := repoPair(t)
	u := newTest(clone, func() error { return nil })
	if err := filepath.WalkDir(clone, func(p string, d os.DirEntry, err error) error {
		return os.Lchown(p, 1000, 1000)
	}); err != nil {
		t.Fatal(err)
	}
	stray := filepath.Join(clone, ".git", "objects", "ab")
	os.Mkdir(stray, 0o755) // made by "sudo git pull": owned by root
	u.fixOwnership()
	fi, _ := os.Stat(stray)
	if st := fi.Sys().(*syscall.Stat_t); st.Uid != 1000 {
		t.Fatalf("still owned by %d", st.Uid)
	}
}

// The updater replaces itself only when an update changed updater/.
func TestReplaceSelfOnlyWhenUpdaterChanged(t *testing.T) {
	for _, path := range []string{"a.txt", "updater/main.go"} {
		origin, clone := repoPair(t)
		u := newTest(clone, func() error { return nil })
		var docker []string
		inner := u.run
		u.run = func(ctx context.Context, owner bool, name string, args ...string) (string, error) {
			if name == "docker" {
				docker = append(docker, strings.Join(args, " "))
				if args[0] == "inspect" {
					return "/home/op/app", nil
				}
				return "", nil
			}
			return inner(ctx, owner, name, args...)
		}
		os.MkdirAll(filepath.Join(origin, "updater"), 0o755)
		os.WriteFile(filepath.Join(origin, path), []byte("new"), 0o644)
		sh(t, origin, "add", ".")
		sh(t, origin, "commit", "-q", "-m", "change "+path)
		u.update(context.Background())
		replaced := false
		for _, c := range docker {
			if strings.Contains(c, "--force-recreate updater") && strings.Contains(c, "/home/op/app:/home/op/app") {
				replaced = true
			}
		}
		if replaced != (path == "updater/main.go") {
			t.Fatalf("%s: replaced=%v, docker calls %v", path, replaced, docker)
		}
	}
}
