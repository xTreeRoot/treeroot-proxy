package main

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"testing"
	hg "treeroot/gopanel/homegateway"
)

func TestEachGatewayOwnsDistinctProxyIdentityAndFailedCreateRollsBack(t *testing.T) {
	app, req := homeFixture(t)
	firstID := int64(0)
	for _, name := range []string{"home A", "home B"} {
		code, v := req("POST", "/api/home", map[string]string{"name": name}, true)
		if code != 200 {
			t.Fatal(code, v)
		}
		id := v["id"].(string)
		u, e := gatewayProxyUser(context.Background(), app.database, id)
		if e != nil || u.number("id") == 1 || u.number("id") == firstID {
			t.Fatal("shared identity", u, e)
		}
		firstID = u.number("id")
		c, e := homeConfig(context.Background(), app.database, id, 1)
		if e != nil || c.Default != "proxy" || len(c.Nodes) != 1 || c.DefaultNode != c.Nodes[0].ID {
			t.Fatal(c, e)
		}
		code, _ = req("POST", "/api/home/"+id+"/proxy-user", nil, true)
		if code != 404 {
			t.Fatal("removed binding endpoint still exists", code)
		}
		c.Nodes = []hg.Node{{ID: "user-1"}}
		c.DefaultNode = "user-1"
		if code, _ = req("PUT", "/api/home/"+id+"/config", c, true); code != 422 {
			t.Fatal("different user's statistics accepted", code)
		}
	}
	var before int
	app.database.QueryRow("SELECT COUNT(*) FROM users").Scan(&before)
	raw, e := os.ReadFile(app.config.XrayConfig)
	if e != nil {
		t.Fatal(e)
	}
	t.Setenv("TREEROOT_TEST_XRAY_FAIL", "1")
	code, v := req("POST", "/api/home", map[string]string{"name": "failing"}, true)
	if code != 503 {
		t.Fatal(code, v)
	}
	var count int
	app.database.QueryRow("SELECT COUNT(*) FROM users").Scan(&count)
	if count != before {
		t.Fatal("orphan account after rollback")
	}
	app.database.QueryRow("SELECT COUNT(*) FROM home_gateways").Scan(&count)
	if count != 2 {
		t.Fatal("orphan gateway after rollback")
	}
	after, _ := os.ReadFile(app.config.XrayConfig)
	if string(raw) != string(after) {
		t.Fatal("Xray not restored")
	}
}
func TestMissingGatewayBindingFailsWithoutOfferingAnotherIdentity(t *testing.T) {
	app, req := homeFixture(t)
	if _, err := app.database.Exec("INSERT INTO home_gateways(id,name,created) VALUES('unbound','invalid-current-state',?)", unixNow()); err != nil {
		t.Fatal(err)
	}
	nodes, err := gatewayNodes(context.Background(), app.database, "unbound")
	if !errors.Is(err, sql.ErrNoRows) || len(nodes) != 0 {
		t.Fatal("unbound gateway offered another account", nodes, err)
	}
	if status, _ := req("POST", "/api/home/unbound/proxy-user", nil, true); status != 404 {
		t.Fatal(status)
	}
}

func TestGatewayAccountCannotBeDeletedDisabledOrReset(t *testing.T) {
	app, req := homeFixture(t)
	status, created := req("POST", "/api/home", map[string]string{"name": "protected"}, true)
	if status != 200 {
		t.Fatal(status, created)
	}
	user, err := gatewayProxyUser(context.Background(), app.database, created["id"].(string))
	if err != nil {
		t.Fatal(err)
	}
	app.routesUsers()
	path := "/api/users/" + fmt.Sprint(user.number("id"))
	for _, action := range []struct {
		method, path string
		body         any
	}{{"DELETE", path, nil}, {"PATCH", path, map[string]bool{"enabled": false}}, {"POST", path + "/reset", nil}} {
		if status, _ := req(action.method, action.path, action.body, true); status != 409 {
			t.Fatal(status, action.path)
		}
	}
}
