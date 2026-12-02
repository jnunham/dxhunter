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
	"testing"
)

func sh(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", args...)
	cmd.Dir = dir
	cmd.Env = append(os.Environ(), "GIT_AUTHOR_NAME=t", "GIT_AUTHOR_EMAIL=t@x", "GIT_COMMITTER_NAME=t", "GIT_COMMITTER_EMAIL=t@x")
	out, err := cmd.CombinedOutput()
	if err != nil {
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
		if name == "docker" {
			return "built", compose()
		}
		return u.exec(ctx, owner, name, args...)
	}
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
