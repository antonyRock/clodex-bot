#!/bin/sh
# «Режим уроков» на роутере Netcraze / Keenetic с Entware: устройству открыты только сайты из списка.
#
#   uroki on <MAC>        — включить режим устройству
#   uroki off <MAC>       — выключить
#   uroki add <домен>     — разрешить сайт (с поддоменами): mos.ru → и school.mos.ru, и www.mos.ru
#   uroki del <домен>     — убрать сайт из списка
#   uroki list            — сайты и устройства в режиме
#   uroki log [N]         — последние N доменов, которые устройства в режиме пытались открыть (по умолчанию 30)
#   uroki apply           — заново применить правила (вызывается сам при перестройке правил роутером)
#
# Как работает: запросы DNS от устройства в режиме уходят на отдельный dnsmasq (порт 5300).
# Домены из списка он отдаёт по-настоящему и записывает их адреса в набор uroki_allow, на всё остальное
# отвечает «нет такого сайта». Межсетевой экран пропускает от устройства только адреса из uroki_allow;
# IPv6 для него закрыт целиком. Другие устройства дома не затрагиваются.
D=/opt/etc/uroki
DOMAINS=$D/domains.txt
MACS=$D/macs.txt
CONF=$D/dnsmasq-uroki.conf
LOG=/opt/var/log/uroki-dns.log
PORT=5300
mkdir -p $D /opt/var/log
touch $DOMAINS $MACS

valid_mac() { echo "$1" | grep -Eq '^([0-9a-f]{2}:){5}[0-9a-f]{2}$'; }
valid_dom() { echo "$1" | grep -Eq '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$'; }

gen_conf() {
	{
		echo "port=$PORT"
		echo "listen-address=192.168.1.1"
		echo "bind-interfaces"
		echo "no-resolv"
		echo "no-hosts"
		echo "cache-size=1000"
		echo "log-queries"
		echo "log-facility=$LOG"
		echo "address=/#/"                       # всё, чего нет в списке, — «нет такого сайта»
		while read -r x; do
			[ -n "$x" ] || continue
			echo "server=/$x/192.168.1.1"       # разрешённое — через DNS роутера
			echo "ipset=/$x/uroki_allow"
		done < $DOMAINS
	} > $CONF
	grep -q "conf-file=$CONF" /opt/etc/dnsmasq.conf 2>/dev/null || {
		echo "# только режим уроков (uroki.sh)" > /opt/etc/dnsmasq.conf
		echo "conf-file=$CONF" >> /opt/etc/dnsmasq.conf
	}
}

restart_dns() {
	/opt/etc/init.d/S56dnsmasq restart >/dev/null 2>&1
}

rules_v4_filter() {
	ipset create uroki_allow hash:ip timeout 86400 -exist
	iptables -N UROKI 2>/dev/null; iptables -F UROKI
	iptables -C FORWARD -j UROKI 2>/dev/null || iptables -I FORWARD 1 -j UROKI
	while read -r mm; do
		[ -n "$mm" ] || continue
		iptables -A UROKI -i br0 -m mac --mac-source "$mm" -m set --match-set uroki_allow dst -j ACCEPT
		iptables -A UROKI -i br0 -m mac --mac-source "$mm" -p tcp -j REJECT --reject-with tcp-reset
		iptables -A UROKI -i br0 -m mac --mac-source "$mm" -j REJECT
	done < $MACS
}

rules_v4_nat() {
	iptables -t nat -N UROKI_DNS 2>/dev/null; iptables -t nat -F UROKI_DNS
	iptables -t nat -C PREROUTING -j UROKI_DNS 2>/dev/null || iptables -t nat -I PREROUTING 1 -j UROKI_DNS
	while read -r mm; do
		[ -n "$mm" ] || continue
		iptables -t nat -A UROKI_DNS -i br0 -m mac --mac-source "$mm" -p udp --dport 53 -j REDIRECT --to-ports $PORT
		iptables -t nat -A UROKI_DNS -i br0 -m mac --mac-source "$mm" -p tcp --dport 53 -j REDIRECT --to-ports $PORT
	done < $MACS
}

rules_v6_filter() {
	ip6tables -N UROKI 2>/dev/null; ip6tables -F UROKI
	ip6tables -C FORWARD -j UROKI 2>/dev/null || ip6tables -I FORWARD 1 -j UROKI
	while read -r mm; do
		[ -n "$mm" ] || continue
		ip6tables -A UROKI -i br0 -m mac --mac-source "$mm" -j REJECT
	done < $MACS
}

apply_all() { rules_v4_filter; rules_v4_nat; rules_v6_filter; }

case "$1" in
on)
	m=$(echo "$2" | tr A-F a-f); valid_mac "$m" || { echo "Нужен MAC вида aa:bb:cc:dd:ee:ff"; exit 2; }
	grep -qx "$m" $MACS || echo "$m" >> $MACS
	gen_conf; restart_dns; apply_all
	command -v conntrack >/dev/null && ip=$(grep -i "$m" /proc/net/arp | awk '{print $1}' | head -1) && [ -n "$ip" ] && conntrack -D -s "$ip" >/dev/null 2>&1
	echo "on $m"
	;;
off)
	m=$(echo "$2" | tr A-F a-f)
	grep -vx "$m" $MACS > $MACS.tmp; mv $MACS.tmp $MACS
	apply_all
	echo "off $m"
	;;
add)
	d=$(echo "$2" | tr A-Z a-z | sed 's#^https\?://##; s#/.*##; s#^www\.##'); valid_dom "$d" || { echo "Не похоже на адрес сайта: $2"; exit 2; }
	grep -qx "$d" $DOMAINS || echo "$d" >> $DOMAINS
	gen_conf; restart_dns
	echo "add $d"
	;;
del)
	d=$(echo "$2" | tr A-Z a-z | sed 's#^https\?://##; s#/.*##; s#^www\.##')
	grep -vx "$d" $DOMAINS > $DOMAINS.tmp; mv $DOMAINS.tmp $DOMAINS
	gen_conf; restart_dns; ipset flush uroki_allow 2>/dev/null
	echo "del $d"
	;;
list)
	echo "domains: $(tr '\n' ' ' < $DOMAINS)"
	echo "macs: $(tr '\n' ' ' < $MACS)"
	;;
log)
	n=${2:-30}
	# строки dnsmasq: "... query[A] example.com from 192.168.1.34" и "... config example.com is NXDOMAIN/0.0.0.0"
	grep -E 'query\[(A|AAAA|HTTPS)\]' $LOG 2>/dev/null | awk '{print $6}' | sed 's/^www\.//' | awk '!seen[$0]++' | tail -n "$n"
	;;
apply)
	apply_all
	;;
*)
	sed -n '2,12p' "$0"; exit 2
	;;
esac
