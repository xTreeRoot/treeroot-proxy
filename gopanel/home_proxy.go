package main

import (
	"context"
	"database/sql"
	"fmt"
	hg "treeroot/gopanel/homegateway"
)

func gatewayProxyUser(ctx context.Context, db querier, id string) (row, error) {
	return one(ctx, db, `SELECT u.id,u.name,u.enabled,EXISTS(SELECT 1 FROM user_archives a WHERE a.user_id=u.id) archived FROM home_proxy_users p JOIN users u ON u.id=p.user_id WHERE p.gateway_id=?`, id)
}
func gatewayNodes(ctx context.Context, db querier, id string) ([]hg.Node, error) {
	user, e := gatewayProxyUser(ctx, db, id)
	if e != nil {
		return nil, e
	}
	if user.number("enabled") != 1 || user.number("archived") != 0 {
		return []hg.Node{}, nil
	}
	return []hg.Node{{ID: fmt.Sprint("user-", user.number("id")), Name: user.text("name")}}, nil
}
func (app *panel) addGatewayProxy(ctx context.Context, tx *sql.Tx, id, name string, change *proxyUserChange) (row, error) {
	user, e := insertProxyUser(ctx, tx, "家庭 · "+name)
	if e != nil {
		return nil, e
	}
	if _, e = tx.Exec("INSERT INTO home_proxy_users VALUES(?,?)", id, user.number("id")); e != nil {
		return nil, e
	}
	if e = app.registerProxyUser(ctx, tx, user, change); e != nil {
		return nil, e
	}
	if _, e = tx.Exec("INSERT INTO audit(ts,action,user_id) VALUES(?,'create_home_proxy_user',?)", unixNow(), user.number("id")); e != nil {
		return nil, e
	}
	return user, nil
}
