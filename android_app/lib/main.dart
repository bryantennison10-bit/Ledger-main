  import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:path/path.dart' as p;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite/sqflite.dart';
import 'package:uuid/uuid.dart';

const kNavy = Color(0xFF0E2A38);
const kAccent = Color(0xFF0F7B5F);
const kBg = Color(0xFFF7F3EE);
const kGreen = Color(0xFF15803D);
const kRed = Color(0xFFD6302B);
const categories = ['Income', 'Food', 'Travel', 'Bills', 'Recharge', 'Shopping', 'Rent', 'Health', 'Other'];
const modes = ['Cash', 'UPI', 'Bank', 'Card'];

IconData iconFor(String c) =>
    const {
      'Income': Icons.payments,
      'Food': Icons.restaurant,
      'Travel': Icons.local_gas_station,
      'Bills': Icons.receipt_long,
      'Recharge': Icons.smartphone,
      'Shopping': Icons.shopping_bag,
      'Rent': Icons.home,
      'Health': Icons.medical_services,
    }[c] ??
    Icons.category;

String money(double v, {int d = 2}) {
  final s = v.abs().toStringAsFixed(d).split('.');
  final ip = s[0].replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (m) => ',');
  return '${v < 0 ? '-' : ''}$ip${d > 0 ? '.${s[1]}' : ''}';
}

String dispDate(String iso) => iso.split('-').reversed.join('-');
String isoDate(DateTime d) =>
    '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

// ------------------------------------------------------------------ model
class Entry {
  String uid, date, details, category, mode;
  double credit, debit;
  int updated;
  bool deleted;
  Entry({
    required this.uid,
    required this.date,
    this.details = '',
    this.category = 'Other',
    this.mode = 'Cash',
    this.credit = 0,
    this.debit = 0,
    this.updated = 0,
    this.deleted = false,
  });

  bool get isCredit => credit > 0;
  double get amount => credit > 0 ? credit : debit;

  factory Entry.fromMap(Map<String, Object?> m) => Entry(
        uid: m['uid'] as String,
        date: m['date'] as String,
        details: (m['details'] ?? '') as String,
        category: (m['category'] ?? '') as String,
        mode: (m['mode'] ?? '') as String,
        credit: ((m['credit'] ?? 0) as num).toDouble(),
        debit: ((m['debit'] ?? 0) as num).toDouble(),
        updated: ((m['updated'] ?? 0) as num).toInt(),
        deleted: m['deleted'] == 1,
      );

  factory Entry.fromJson(Map<String, dynamic> j) {
    DateTime.parse(j['date'] as String); // galat date ho to throw -> skip
    return Entry(
      uid: j['uid'].toString(),
      date: j['date'] as String,
      details: '${j['details'] ?? ''}',
      category: '${j['category'] ?? ''}',
      mode: '${j['mode'] ?? ''}',
      credit: ((j['credit'] ?? 0) as num).toDouble(),
      debit: ((j['debit'] ?? 0) as num).toDouble(),
      updated: ((j['updated'] ?? 0) as num).toInt(),
      deleted: j['deleted'] == true || j['deleted'] == 1,
    );
  }

  Map<String, Object?> toMap({int dirty = 0}) => {
        'uid': uid, 'date': date, 'details': details, 'category': category, 'mode': mode,
        'credit': credit, 'debit': debit, 'updated': updated, 'deleted': deleted ? 1 : 0, 'dirty': dirty,
      };

  Map<String, dynamic> toJson() => {
        'uid': uid, 'date': date, 'details': details, 'category': category, 'mode': mode,
        'credit': credit, 'debit': debit, 'updated': updated, 'deleted': deleted,
      };
}

// --------------------------------------------------------- database + sync
class Store {
  late Database db;

  Future<void> open() async {
    db = await openDatabase(
      p.join(await getDatabasesPath(), 'ledger.db'),
      version: 1,
      onCreate: (d, v) => d.execute('CREATE TABLE entries('
          'uid TEXT PRIMARY KEY, date TEXT, details TEXT, category TEXT, mode TEXT, '
          'credit REAL, debit REAL, updated INTEGER, deleted INTEGER DEFAULT 0, dirty INTEGER DEFAULT 0)'),
    );
  }

  Future<List<Entry>> all() async {
    final r = await db.query('entries', where: 'deleted=0', orderBy: 'date ASC, updated ASC');
    return r.map(Entry.fromMap).toList();
  }

  Future<void> save(Entry e) async {
    e.updated = DateTime.now().millisecondsSinceEpoch;
    await db.insert('entries', e.toMap(dirty: 1), conflictAlgorithm: ConflictAlgorithm.replace);
  }

  Future<void> remove(Entry e) async {
    e.deleted = true; // soft delete, taaki sync se Sheet/desktop se bhi hate
    await save(e);
  }

  // Apps Script POST ko 302 deta hai: redirect par GET karna padta hai
  Future<String> _post(String url, String body) async {
    final c = http.Client();
    try {
      final req = http.Request('POST', Uri.parse(url))
        ..followRedirects = false
        ..headers['Content-Type'] = 'application/json'
        ..body = body;
      var r = await http.Response.fromStream(await c.send(req).timeout(const Duration(seconds: 60)));
      var hops = 0;
      while ({301, 302, 303, 307, 308}.contains(r.statusCode) && hops++ < 5) {
        final loc = r.headers['location'];
        if (loc == null) break;
        r = await http.Response.fromStream(
            await c.send(http.Request('GET', Uri.parse(loc))).timeout(const Duration(seconds: 60)));
      }
      if (r.statusCode != 200) throw 'HTTP ${r.statusCode} - check the URL or deployment access';
      return utf8.decode(r.bodyBytes);
    } finally {
      c.close();
    }
  }

  Map<String, dynamic> _parse(String raw) {
    try {
      return jsonDecode(raw) as Map<String, dynamic>;
    } catch (_) {
      throw 'No JSON from Sheet - does the URL end in /exec? Is access set to "Anyone"?';
    }
  }

  /// Returns [pushed, pulled]
  Future<List<int>> sync(String url, String token) async {
    final prefs = await SharedPreferences.getInstance();
    final since = prefs.getInt('since') ?? 0;
    final sent = (await db.query('entries', where: 'dirty=1')).map(Entry.fromMap).toList();
    final raw = await _post(
        url, jsonEncode({'token': token, 'since': since, 'entries': sent.map((e) => e.toJson()).toList()}));
    final resp = _parse(raw);
    if (resp['ok'] != true) throw '${resp['error'] ?? 'unknown error'}';

    var pulled = 0;
    await db.transaction((t) async {
      for (final e in sent) {
        await t.update('entries', {'dirty': 0}, where: 'uid=? AND updated=?', whereArgs: [e.uid, e.updated]);
      }
      for (final j in (resp['entries'] as List? ?? [])) {
        try {
          final e = Entry.fromJson(j as Map<String, dynamic>);
          final cur = await t.query('entries', columns: ['updated'], where: 'uid=?', whereArgs: [e.uid]);
          if (cur.isEmpty) {
            await t.insert('entries', e.toMap());
            if (!e.deleted) pulled++;
          } else if (e.updated > (cur.first['updated'] as num).toInt()) {
            await t.insert('entries', e.toMap(), conflictAlgorithm: ConflictAlgorithm.replace);
            pulled++;
          }
        } catch (_) {/* kharab row skip */}
      }
    });
    await prefs.setInt('since', (resp['server_rev'] as num?)?.toInt() ?? since);
    return [sent.length, pulled];
  }
}

// -------------------------------------------------------------------- app
Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final store = Store();
  await store.open();
  runApp(MaterialApp(
    title: 'Daily Ledger',
    debugShowCheckedModeBanner: false,
    theme: ThemeData(useMaterial3: true, colorSchemeSeed: kAccent, scaffoldBackgroundColor: kBg),
    home: Home(store: store),
  ));
}

class Home extends StatefulWidget {
  final Store store;
  const Home({super.key, required this.store});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> {
  List<Entry> all = [];
  String month = 'All', q = '', type = 'All';
  String status = 'Sync off';
  Color statusColor = Colors.white70;
  bool syncing = false;
  Timer? debounce, periodic;

  @override
  void initState() {
    super.initState();
    _load().then((_) => doSync());
    periodic = Timer.periodic(const Duration(seconds: 60), (_) => doSync());
  }

  @override
  void dispose() {
    debounce?.cancel();
    periodic?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    all = await widget.store.all();
    if (mounted) setState(() {});
  }

  void schedule() {
    debounce?.cancel();
    debounce = Timer(const Duration(milliseconds: 1500), doSync);
  }

  void snack(String m) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(m)));

  Future<void> doSync({bool manual = false}) async {
    if (syncing) return;
    final prefs = await SharedPreferences.getInstance();
    final url = prefs.getString('url') ?? '', token = prefs.getString('token') ?? '';
    if (url.isEmpty || token.isEmpty) {
      if (manual) await openSettings();
      return;
    }
    if (!mounted) return;
    setState(() {
      syncing = true;
      status = 'Syncing...';
      statusColor = Colors.amber;
    });
    try {
      final r = await widget.store.sync(url, token);
      final t = TimeOfDay.now();
      status = 'Synced ${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}  ↑${r[0]} ↓${r[1]}';
      statusColor = const Color(0xFF86EFAC);
      await _load();
    } catch (e) {
      status = 'Sync error';
      statusColor = const Color(0xFFFCA5A5);
      if (manual && mounted) snack('$e');
    }
    if (mounted) setState(() => syncing = false);
  }

  Future<void> openSettings() async {
    final prefs = await SharedPreferences.getInstance();
    final u = TextEditingController(text: prefs.getString('url') ?? '');
    final t = TextEditingController(text: prefs.getString('token') ?? '');
    if (!mounted) return;
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Sync setup'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(controller: u, decoration: const InputDecoration(labelText: 'Apps Script URL (/exec)')),
          TextField(controller: t, obscureText: true, decoration: const InputDecoration(labelText: 'Secret token')),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Save & Sync')),
        ],
      ),
    );
    if (ok != true) return;
    final url = u.text.trim(), tok = t.text.trim();
    if (!url.startsWith('https://script.google.com/') || !url.endsWith('/exec') || tok.isEmpty) {
      if (mounted) snack('URL must look like https://script.google.com/.../exec and token cannot be empty');
      return;
    }
    await prefs.setString('url', url);
    await prefs.setString('token', tok);
    await prefs.setInt('since', 0); // naye setup par poora data pull ho
    doSync(manual: true);
  }

  Future<void> edit(Entry? e) async {
    final r = await showModalBottomSheet<Entry>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (_) => EntryForm(entry: e),
    );
    if (r != null) {
      await widget.store.save(r);
      await _load();
      schedule();
    }
  }

  List<Entry> get shown => all
      .where((e) =>
          (month == 'All' || e.date.startsWith(month)) &&
          (type == 'All' || e.isCredit == (type == 'Income')) &&
          (q.isEmpty || e.details.toLowerCase().contains(q) || e.category.toLowerCase().contains(q)))
      .toList();

  Widget _mini(String t, double v, Color c) => Expanded(
        child: Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: Colors.white10, borderRadius: BorderRadius.circular(14)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(t, style: const TextStyle(color: Colors.white70, fontSize: 12)),
            const SizedBox(height: 2),
            Text('₹${money(v)}', style: TextStyle(color: c, fontWeight: FontWeight.bold, fontSize: 16)),
          ]),
        ),
      );

  Widget _row(Entry e) {
    final c = e.isCredit ? kGreen : kRed;
    final title = e.details.isEmpty ? e.category : e.details;
    return Dismissible(
      key: ValueKey(e.uid),
      direction: DismissDirection.endToStart,
      background: Container(
        margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
        decoration: BoxDecoration(color: kRed, borderRadius: BorderRadius.circular(14)),
        alignment: Alignment.centerRight,
        padding: const EdgeInsets.only(right: 20),
        child: const Icon(Icons.delete, color: Colors.white),
      ),
      confirmDismiss: (_) async =>
          await showDialog<bool>(
            context: context,
            builder: (c) => AlertDialog(
              title: const Text('Delete?'),
              content: Text(title),
              actions: [
                TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('No')),
                TextButton(onPressed: () => Navigator.pop(c, true), child: const Text('Delete')),
              ],
            ),
          ) ??
          false,
      onDismissed: (_) {
        all.removeWhere((x) => x.uid == e.uid);
        setState(() {});
        widget.store.remove(e).then((_) => schedule());
      },
      child: Card(
        margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
        elevation: 0,
        color: Colors.white,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
        child: ListTile(
          onTap: () => edit(e),
          leading: CircleAvatar(
              backgroundColor: c.withValues(alpha: .12), child: Icon(iconFor(e.category), color: c, size: 20)),
          title: Text(title, maxLines: 1, overflow: TextOverflow.ellipsis),
          subtitle: Text('${e.category} • ${e.mode}'),
          trailing: Text('${e.isCredit ? '+' : '−'} ₹${money(e.amount)}',
              style: TextStyle(color: c, fontWeight: FontWeight.bold, fontSize: 15)),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final list = shown..sort((a, b) {
      final c = b.date.compareTo(a.date);
      return c != 0 ? c : b.updated.compareTo(a.updated);
    });
    var bal = 0.0;
    for (final e in all) {
      bal += e.credit - e.debit;
    }
    final byCat = <String, double>{};
    for (final e in list) {
      if (e.debit > 0) byCat[e.category] = (byCat[e.category] ?? 0) + e.debit;
    }
    final months = (all.map((e) => e.date.substring(0, 7)).toSet().toList()..sort()).reversed.toList();
    // panel ka month: filter wala, 'All' ho to current month
    final curM = month == 'All' ? isoDate(DateTime.now()).substring(0, 7) : month;
    final y = int.parse(curM.substring(0, 4)), mo = int.parse(curM.substring(5));
    final prevM = isoDate(DateTime(y, mo - 1)).substring(0, 7);
    var curExp = 0.0, curInc = 0.0, prevExp = 0.0, totExp = 0.0;
    for (final e in all) {
      totExp += e.debit;
      if (e.date.startsWith(curM)) {
        curExp += e.debit;
        curInc += e.credit;
      }
      if (e.date.startsWith(prevM)) prevExp += e.debit;
    }
    if (month != 'All' && !months.contains(month)) {
      months
        ..add(month)
        ..sort((a, b) => b.compareTo(a));
    }
    const names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    String label(String m) => '${names[int.parse(m.substring(5)) - 1]} ${m.substring(0, 4)}';
    Widget arrow(IconData i, int step) => IconButton(
          visualDensity: VisualDensity.compact,
          icon: Icon(i, color: Colors.white),
          onPressed: () => setState(() => month = isoDate(DateTime(y, mo + step)).substring(0, 7)),
        );
    final cats = byCat.entries.toList()..sort((a, b) => b.value.compareTo(a.value));

    // din ka net total: income (+) minus expense (-), us din ki saari entries ka
    final dayNet = <String, double>{};
    for (final e in all) {
      dayNet[e.date] = (dayNet[e.date] ?? 0) + e.credit - e.debit;
    }

    final rows = <Widget>[];
    String? last;
    for (final e in list) {
      if (e.date != last) {
        last = e.date;
        final net = dayNet[e.date] ?? 0;
        final nc = net > 0 ? kGreen : (net < 0 ? kRed : Colors.black54);
        final sign = net > 0 ? '+' : (net < 0 ? '−' : '');
        rows.add(Padding(
          padding: const EdgeInsets.fromLTRB(20, 14, 20, 6),
          child: Row(children: [
            Expanded(
              child: Text(dispDate(e.date),
                  style: const TextStyle(color: Colors.black54, fontWeight: FontWeight.w600)),
            ),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(color: nc.withValues(alpha: .12), borderRadius: BorderRadius.circular(20)),
              child: Text('Day total  $sign ₹${money(net.abs())}',
                  style: TextStyle(color: nc, fontWeight: FontWeight.bold, fontSize: 13)),
            ),
          ]),
        ));
      }
      rows.add(_row(e));
    }

    return Scaffold(
      appBar: AppBar(
        backgroundColor: kNavy,
        foregroundColor: Colors.white,
        title: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('Daily Ledger', style: TextStyle(fontWeight: FontWeight.bold)),
          Text(status, style: TextStyle(fontSize: 11, color: statusColor)),
        ]),
        actions: [
          IconButton(
            tooltip: 'Sync now',
            onPressed: () => doSync(manual: true),
            icon: syncing
                ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                : const Icon(Icons.sync),
          ),
          IconButton(tooltip: 'Sync setup', onPressed: openSettings, icon: const Icon(Icons.settings)),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        backgroundColor: kAccent,
        foregroundColor: Colors.white,
        onPressed: () => edit(null),
        icon: const Icon(Icons.add),
        label: const Text('Add'),
      ),
      body: RefreshIndicator(
        onRefresh: () => doSync(manual: true),
        child: ListView(padding: const EdgeInsets.only(bottom: 96), children: [
          Container(
            margin: const EdgeInsets.all(16),
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(color: kNavy, borderRadius: BorderRadius.circular(20)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                arrow(Icons.chevron_left, -1),
                Expanded(
                  child: Text(label(curM),
                      textAlign: TextAlign.center,
                      style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
                ),
                arrow(Icons.chevron_right, 1),
              ]),
              Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    const Text('Monthly expense', style: TextStyle(color: Colors.white70)),
                    FittedBox(
                      child: Text('₹${money(curExp)}',
                          style: const TextStyle(
                              fontSize: 30, fontWeight: FontWeight.bold, color: Color(0xFFFCA5A5))),
                    ),
                  ]),
                ),
                const SizedBox(width: 12),
                Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                  Text(label(prevM), style: const TextStyle(color: Colors.white70, fontSize: 12)),
                  Text('₹${money(prevExp)}',
                      style: const TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold)),
                ]),
              ]),
              const Divider(color: Colors.white24, height: 24),
              Row(children: [
                _mini('Total expense', totExp, const Color(0xFFFCA5A5)),
                const SizedBox(width: 10),
                _mini('Balance', bal, bal >= 0 ? const Color(0xFF4ADE80) : const Color(0xFFFCA5A5)),
              ]),
              const SizedBox(height: 8),
              Text('Monthly income: ₹${money(curInc)}', style: const TextStyle(color: Color(0xFF4ADE80))),
            ]),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: SegmentedButton<String>(
              segments: const [
                ButtonSegment(value: 'All', label: Text('All')),
                ButtonSegment(value: 'Income', label: Text('Income')),
                ButtonSegment(value: 'Expense', label: Text('Expense')),
              ],
              selected: {type},
              onSelectionChanged: (s) => setState(() => type = s.first),
            ),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: Row(children: [
              DropdownButton<String>(
                value: month,
                underline: const SizedBox(),
                items: ['All', ...months].map((m) => DropdownMenuItem(value: m, child: Text(m))).toList(),
                onChanged: (v) => setState(() => month = v ?? 'All'),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: TextField(
                  onChanged: (v) => setState(() => q = v.trim().toLowerCase()),
                  decoration: InputDecoration(
                    hintText: 'Search',
                    prefixIcon: const Icon(Icons.search),
                    isDense: true,
                    filled: true,
                    fillColor: Colors.white,
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
                  ),
                ),
              ),
            ]),
          ),
          if (cats.isNotEmpty)
            SizedBox(
              height: 48,
              child: ListView(
                scrollDirection: Axis.horizontal,
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
                children: cats
                    .map((c) => Padding(
                          padding: const EdgeInsets.only(right: 8),
                          child: Chip(
                            backgroundColor: Colors.white,
                            avatar: Icon(iconFor(c.key), size: 16, color: kAccent),
                            label: Text('${c.key} ₹${money(c.value, d: 0)}'),
                          ),
                        ))
                    .toList(),
              ),
            ),
          if (rows.isEmpty)
            const Padding(padding: EdgeInsets.all(40), child: Center(child: Text('No entries'))),
          ...rows,
        ]),
      ),
    );
  }
}

// ------------------------------------------------------------- add / edit
class EntryForm extends StatefulWidget {
  final Entry? entry;
  const EntryForm({super.key, this.entry});
  @override
  State<EntryForm> createState() => _EntryFormState();
}

class _EntryFormState extends State<EntryForm> {
  late DateTime date;
  late String cat, mode;
  late bool income;
  final details = TextEditingController(), amount = TextEditingController();
  String? err;

  @override
  void initState() {
    super.initState();
    final e = widget.entry;
    date = e != null ? DateTime.parse(e.date) : DateTime.now();
    cat = e != null && categories.contains(e.category) ? e.category : (e == null ? 'Food' : 'Other');
    mode = e != null && modes.contains(e.mode) ? e.mode : 'Cash';
    income = e?.isCredit ?? false;
    details.text = e?.details ?? '';
    if (e != null) amount.text = e.amount.toStringAsFixed(e.amount % 1 == 0 ? 0 : 2);
  }

  void save() {
    final a = double.tryParse(amount.text.replaceAll(',', '').trim());
    if (a == null || a <= 0) {
      setState(() => err = 'Enter a valid amount greater than 0');
      return;
    }
    Navigator.pop(
      context,
      Entry(
        uid: widget.entry?.uid ?? const Uuid().v4(),
        date: isoDate(date),
        details: details.text.trim(),
        category: cat,
        mode: mode,
        credit: income ? a : 0,
        debit: income ? 0 : a,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(20, 20, 20, 20 + MediaQuery.of(context).viewInsets.bottom),
      child: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(widget.entry == null ? 'Add Transaction' : 'Edit Transaction',
              style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
          const SizedBox(height: 14),
          SegmentedButton<bool>(
            segments: const [
              ButtonSegment(value: false, label: Text('Expense (Dr)')),
              ButtonSegment(value: true, label: Text('Income (Cr)')),
            ],
            selected: {income},
            onSelectionChanged: (s) => setState(() => income = s.first),
          ),
          const SizedBox(height: 14),
          TextField(
            controller: amount,
            autofocus: widget.entry == null,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(labelText: 'Amount (₹)', errorText: err, border: const OutlineInputBorder()),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: details,
            textCapitalization: TextCapitalization.sentences,
            decoration: const InputDecoration(labelText: 'Details', border: OutlineInputBorder()),
          ),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(
              child: DropdownButtonFormField<String>(
                initialValue: cat,
                decoration: const InputDecoration(labelText: 'Category', border: OutlineInputBorder()),
                items: categories.map((c) => DropdownMenuItem(value: c, child: Text(c))).toList(),
                onChanged: (v) => setState(() => cat = v ?? cat),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: DropdownButtonFormField<String>(
                initialValue: mode,
                decoration: const InputDecoration(labelText: 'Mode', border: OutlineInputBorder()),
                items: modes.map((c) => DropdownMenuItem(value: c, child: Text(c))).toList(),
                onChanged: (v) => setState(() => mode = v ?? mode),
              ),
            ),
          ]),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            icon: const Icon(Icons.calendar_today, size: 18),
            label: Text(dispDate(isoDate(date))),
            onPressed: () async {
              final d = await showDatePicker(
                  context: context, initialDate: date, firstDate: DateTime(2020), lastDate: DateTime(2100));
              if (d != null) setState(() => date = d);
            },
          ),
          const SizedBox(height: 16),
          SizedBox(
            width: double.infinity,
            child: FilledButton(
              style: FilledButton.styleFrom(backgroundColor: kAccent, minimumSize: const Size(0, 48)),
              onPressed: save,
              child: Text(widget.entry == null ? 'Add' : 'Update'),
            ),
          ),
        ]),
      ),
    );
  }
}
