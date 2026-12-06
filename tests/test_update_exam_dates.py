"""Offline regression tests; run with PYTHONDONTWRITEBYTECODE=1."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock, call

SPEC = importlib.util.spec_from_file_location('update_exam_dates', Path(__file__).resolve().parents[1] / 'scripts/update_exam_dates.py')
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)

CPA = '''经财政部注册会计师考试委员会批准，现将2026年注册会计师全国统一考试报名时间和考试时间公告如下：
一、报名时间 2026年4月7日早8:00—4月30日晚8:00。
二、交费时间 2026年6月15日—30日（每天早8:00—晚8:00）。
三、考试时间 内地及港澳地区考试：2026年8月29日—30日举行专业阶段考试，2026年8月30日举行综合阶段考试。
欧洲考区考试（比利时当地时间）：2026年9月5日—6日举行专业阶段考试，2026年9月6日举行综合阶段考试。'''
INTERMEDIATE = '''经财政部、人力资源社会保障部研究决定，2026年度全国会计专业技术资格考试采用无纸化方式。
1.初级会计资格考试于2026年5月16日至18日举行，共6个批次。
2.中级会计资格考试于2026年9月5日至6日举行，共2个批次。
3.高级会计资格考试于2026年5月16日举行，共1个批次。
2026年6月12日至7月2日，全国会计人员统一服务管理平台开通中级会计资格考试报名。'''
FUND = '''中国证券投资基金业协会（以下简称协会）将于11月28日在39个城市举办基金从业资格全国统一考试，现将有关事项公告如下：
2026年11月份全国统一考试具体时间如下：考试时间 报名起止时间 准考证打印时间 11月28日 11月3日至6日 11月25日至28日'''
ANNUAL = '''中国证券投资基金业协会现将2026年度考试计划公告如下：具体报名时间、考试时间、考试地点等以当期考试公告为准。
附件1 2026年度基金从业资格考试计划 项目 考试名称 考试时间 考试地点 基金从业人员资格考试 全国统一考试
2026年5月23日 北京、上海、深圳等39个城市举行 2026年11月28日 行业专场考试 2026年1月 行业机构考点 2026年4月 2026年7月 2026年9月
附件2 2026年度董监高水平评价测试和基金经理法律知识考试计划 第1次 2026年1月22日'''
TITLES = {'cpa': '关于发布2026年注册会计师全国统一考试报名时间和考试时间的公告',
          'intermediate': '关于2026年度全国会计专业技术资格考试考务日程安排及有关事项的通知',
          'fund': '2026年11月基金从业资格考试公告'}


def article(title, body):
    return f'<html><head><title>{title}</title></head><body>导航2027年1月1日<div class="content TRS_Editor"><style>假2026年1月1日</style><div class="TRS_Editor"><p>{body}</p></div></div></body></html>'


class FakeFetcher:
    def __init__(self, pages=None, fail=None):
        self.pages = pages or {}
        self.fail = fail or set()
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if url in self.fail:
            raise OSError('simulated offline')
        if url in self.pages:
            return self.pages[url]
        # Listing pages have no announcements and explicitly one page.
        if url.endswith('/') or '/index_' in url:
            return '<html><script>var countPage = 1;</script></html>'
        raise OSError('missing mock page')


def seeded_fetcher():
    pages = {}
    for kind in ('cpa', 'intermediate'):
        pages[m.PROVIDERS[kind][2][0]] = article(TITLES[kind], CPA if kind == 'cpa' else INTERMEDIATE)
    seeds = m.PROVIDERS['fund'][2]
    pages[seeds[0]] = article('中国证券投资基金业协会关于发布2026年度考试计划的公告', ANNUAL)
    pages[seeds[1]] = article('2026年5月基金从业资格考试公告', FUND.replace('11月', '5月').replace('28日', '23日'))
    pages[seeds[2]] = article(TITLES['fund'], FUND)
    return FakeFetcher(pages)


class ExtractionTests(unittest.TestCase):
    def parse(self, kind, body, title=None, year=2026):
        return m.parse_sessions(kind, m.Page(article(title or TITLES[kind], body)), year,
                                m.PROVIDERS[kind][2][0])

    def test_cpa_mainland_professional_not_registration_europe_or_comprehensive(self):
        dates = self.parse('cpa', CPA)
        self.assertEqual([(s['date'], s['endDate']) for s in dates], [('2026-08-29', '2026-08-30')])
        self.assertEqual(dates[0]['label'], '内地及港澳专业阶段')

    def test_cpa_europe_only_rejected(self):
        self.assertEqual(self.parse('cpa', CPA.split('欧洲考区')[1]), [])

    def test_intermediate_not_junior_senior_or_registration(self):
        dates = self.parse('intermediate', INTERMEDIATE)
        self.assertEqual([(s['date'], s['endDate']) for s in dates], [('2026-09-05', '2026-09-06')])

    def test_fund_november_28_not_registration(self):
        self.assertEqual([s['date'] for s in self.parse('fund', FUND)], ['2026-11-28'])

    def test_annual_national_only(self):
        title = '中国证券投资基金业协会关于发布2026年度考试计划的公告'
        self.assertEqual([s['date'] for s in self.parse('fund', ANNUAL, title)], ['2026-05-23', '2026-11-28'])

    def test_wrong_year_never_inferred(self):
        for kind, body in [('cpa', CPA), ('intermediate', INTERMEDIATE), ('fund', FUND)]:
            self.assertEqual(self.parse(kind, body, year=2027), [])

    def test_broken_html_and_missing_body(self):
        with self.assertRaises(ValueError):
            m.parse_sessions('fund', m.Page('<title>2026年11月基金从业资格考试公告</title>11月28日'), 2026, m.PROVIDERS['fund'][2][0])
        page = m.Page('<title>x</title><div class=TRS_Editor><p>中级会计资格考试于2026年9月5日至6日举行')
        self.assertEqual(m.parse_sessions('intermediate', page, 2026, m.PROVIDERS['intermediate'][2][0])[0]['date'], '2026-09-05')

    def test_nested_body_not_duplicated_and_style_removed(self):
        page = m.Page(article('标题', CPA))
        self.assertEqual(page.body.count('经财政部'), 1)
        self.assertNotIn('假2026', page.body)
        self.assertNotIn('导航', page.body)

    def test_invalid_calendar_date_rejected(self):
        with self.assertRaises(ValueError):
            self.parse('fund', FUND.replace('11月28日', '11月31日'))

    def test_redirect_and_request_budget(self):
        with self.assertRaises(ValueError):
            m._OfficialRedirect().redirect_request(None, None, 302, '', {}, 'https://evil.test/')
        with self.assertRaises(RuntimeError):
            m.Fetcher(max_requests=0)('https://www.amac.org.cn/')
        self.assertFalse(m.official_url('https://mof.gov.cn:invalid/'))

    def test_fetcher_retries_transient_errors_with_budget(self):
        fetcher = m.Fetcher(max_requests=2)
        error = m.urllib.error.HTTPError('https://cicpa.org.cn/', 502, 'Bad Gateway', {}, None)
        with patch.object(fetcher.opener, 'open', side_effect=error) as opened:
            with self.assertRaises(m.urllib.error.HTTPError):
                fetcher('https://cicpa.org.cn/')
            self.assertEqual(opened.call_count, 2)
        self.assertEqual(fetcher.count, 2)
        with self.assertRaises(RuntimeError):
            fetcher('https://cicpa.org.cn/')
        fetcher = m.Fetcher()
        error = m.urllib.error.HTTPError('https://cicpa.org.cn/', 404, 'Not Found', {}, None)
        with patch.object(fetcher.opener, 'open', side_effect=error) as opened:
            with self.assertRaises(m.urllib.error.HTTPError):
                fetcher('https://cicpa.org.cn/')
            self.assertEqual(opened.call_count, 1)

    def test_transient_failure_recovers_after_delayed_third_attempt(self):
        url = 'https://cicpa.org.cn/xxfb/tzgg/'
        fetcher = m.Fetcher()
        response = MagicMock()
        response.__enter__.return_value = response
        response.url = url
        response.headers = {'Content-Type': 'text/html; charset=utf-8'}
        response.read.return_value = '官方公告'.encode()
        outage = m.urllib.error.HTTPError(url, 503, 'Unavailable', {}, None)
        with patch.object(fetcher.opener, 'open', side_effect=[outage, outage, response]) as opened, patch.object(m.time, 'sleep') as sleep:
            self.assertEqual(fetcher(url), '官方公告')
            self.assertEqual(opened.call_count, 3)
            self.assertEqual(sleep.call_args_list, [call(1), call(3)])
        self.assertEqual(fetcher.count, 3)

    def test_http_diagnostic_contains_source_and_status(self):
        url = m.PROVIDERS['intermediate'][0]
        error = m.urllib.error.HTTPError(url, 503, 'Unavailable', {}, None)
        message = m.retrieval_error('List retrieval', url, error)
        self.assertIn(url, message)
        self.assertIn('HTTP 503', message)

    def test_encoding(self):
        text = '<meta http-equiv="Content-Type" content="text/html; charset=gb2312">中级考试'
        self.assertEqual(m.decode_html(text.encode('gb18030')), text)
        self.assertEqual(m.decode_html('基金从业'.encode(), 'text/html; charset=UTF-8'), '基金从业')

    def test_official_domains_only(self):
        for url in ['https://cicpa.org.cn/a', 'https://www.amac.org.cn/a', 'https://kjs.mof.gov.cn/a']:
            self.assertTrue(m.official_url(url))
        for url in ['https://cicpa.org.cn.evil.test/a', 'https://evilcicpa.org.cn/a', 'http://amac.org.cn/a', 'file:///test', 'https://user:secret@mof.gov.cn/a']:
            self.assertFalse(m.official_url(url))
        with self.assertRaises(ValueError):
            m.Fetcher()('https://example.com/')


class CollectionTests(unittest.TestCase):
    def test_current_and_next_year(self):
        result = m.collect(2026, fetcher=seeded_fetcher(), now='2026-11-12T01:00:00Z')
        self.assertEqual(result['version'], 1)
        for kind in m.PROVIDERS:
            self.assertEqual(result['years']['2026'][kind]['status'], 'published')
            self.assertEqual(result['years']['2027'][kind]['status'], 'unpublished')
        self.assertEqual([s['date'] for s in result['years']['2026']['fund']['sessions']], ['2026-05-23', '2026-11-28'])
        self.assertIn('/202611/', result['years']['2026']['fund']['sessions'][-1]['sourceUrl'])

    def test_next_year_discovered_from_list_not_seed(self):
        fetcher = seeded_fetcher()
        base = m.PROVIDERS['cpa'][0]
        url = base + '202612/t20261210_99999.html'
        title = TITLES['cpa'].replace('2026', '2027')
        fetcher.pages[base] = f'<ul><li><a href="./202612/t20261210_99999.html">{title}</a></li></ul><script>var countPage=1;</script>'
        fetcher.pages[url] = article(title, CPA.replace('2026', '2027'))
        result = m.collect(2026, fetcher=fetcher)
        self.assertEqual(result['years']['2027']['cpa']['status'], 'published')
        self.assertEqual(result['years']['2027']['cpa']['sessions'][0]['date'], '2027-08-29')
        self.assertIn(url, fetcher.calls)

    def test_network_failure_preserves_previous_dates(self):
        old = m.collect(2026, fetcher=seeded_fetcher())
        before = copy.deepcopy(old)
        fetcher = FakeFetcher(fail=set(m.PROVIDERS[k][0] for k in m.PROVIDERS))
        result = m.collect(2026, old, fetcher)
        self.assertEqual(old, before)
        for kind in m.PROVIDERS:
            entry = result['years']['2026'][kind]
            self.assertEqual(entry['status'], 'stale')
            self.assertEqual(entry['sessions'], old['years']['2026'][kind]['sessions'])
            self.assertIn('error', entry)

    def test_failed_refresh_does_not_claim_new_verification(self):
        old = m.collect(2026, fetcher=seeded_fetcher(), now='2026-11-01T00:00:00Z')
        failed = FakeFetcher(fail={m.PROVIDERS[k][0] for k in m.PROVIDERS})
        result = m.collect(2026, old, failed, now='2026-11-12T00:00:00Z')
        for kind in m.PROVIDERS:
            entry = result['years']['2026'][kind]
            self.assertEqual(entry['attemptedAt'], '2026-11-12T00:00:00Z')
            self.assertEqual(entry['checkedAt'], '2026-11-01T00:00:00Z')
            self.assertTrue(all(s['verifiedAt'] == '2026-11-01T00:00:00Z' for s in entry['sessions']))
        self.assertIsNone(result['years']['2027']['fund']['checkedAt'])

    def test_mixed_fund_refresh_preserves_per_session_verification(self):
        old = m.collect(2026, fetcher=seeded_fetcher(), now='2026-11-01T00:00:00Z')
        fetcher = seeded_fetcher()
        fetcher.fail.update(m.PROVIDERS['fund'][2][:2])
        result = m.collect(2026, old, fetcher, now='2026-11-12T00:00:00Z')
        entry = result['years']['2026']['fund']
        self.assertEqual(entry['status'], 'stale')
        self.assertEqual(entry['checkedAt'], '2026-11-12T00:00:00Z')
        self.assertEqual(entry['sessions'][0]['verifiedAt'], '2026-11-01T00:00:00Z')
        self.assertEqual(entry['sessions'][1]['verifiedAt'], '2026-11-12T00:00:00Z')

    def test_bad_announcement_preserves_old(self):
        old = m.collect(2026, fetcher=seeded_fetcher())
        fetcher = seeded_fetcher()
        fetcher.pages[m.PROVIDERS['cpa'][2][0]] = '<title>' + TITLES['cpa'] + '</title><p>broken no body</p>'
        result = m.collect(2026, old, fetcher)
        self.assertEqual(result['years']['2026']['cpa']['status'], 'stale')
        self.assertEqual(result['years']['2026']['cpa']['sessions'], old['years']['2026']['cpa']['sessions'])

    def test_foreign_and_deep_links_never_followed(self):
        fetcher = seeded_fetcher()
        base = m.PROVIDERS['cpa'][0]
        title = TITLES['cpa'].replace('2026', '2027')
        fetcher.pages[base] = f'<a href="https://example.com/202612/t20261210_9.html">{title}</a><a href="./extra/deep/202612/t20261210_9.html">{title}</a><script>var countPage=1;</script>'
        result = m.collect(2026, fetcher=fetcher)
        self.assertEqual(result['years']['2027']['cpa']['status'], 'unpublished')
        self.assertFalse(any('example.com' in u or '/extra/' in u for u in fetcher.calls))

    def test_broken_list_is_stale_not_unpublished(self):
        fetcher = seeded_fetcher()
        fetcher.pages[m.PROVIDERS['fund'][0]] = '<html>maintenance</html>'
        result = m.collect(2026, fetcher=fetcher)
        self.assertEqual(result['years']['2027']['fund']['status'], 'stale')
        self.assertIn('error', result['years']['2027']['fund'])

    def test_old_nonofficial_sessions_not_retained(self):
        old = m.collect(2026, fetcher=seeded_fetcher())
        old['years']['2026']['cpa']['sessions'][0]['sourceUrl'] = 'https://example.com/'
        result = m.collect(2026, old, FakeFetcher())
        self.assertEqual(result['years']['2026']['cpa']['sessions'], [])

    def test_pagination_budget(self):
        fetcher = seeded_fetcher()
        for kind, (base, ext, seeds) in m.PROVIDERS.items():
            for index in range(3):
                fetcher.pages[base if index == 0 else base + f'index_{index}.{ext}'] = '<script>var countPage=999;</script>'
        m.collect(2026, fetcher=fetcher, max_pages=3)
        self.assertLessEqual(len(fetcher.calls), 9 + 5)
        self.assertFalse(any('index_3' in url for url in fetcher.calls))

    def test_known_next_year_source_reverified_after_leaving_list(self):
        fetcher = seeded_fetcher()
        base = m.PROVIDERS['cpa'][0]
        url = base + '202612/t20261203_66207.html'
        title = TITLES['cpa'].replace('2026', '2027')
        fetcher.pages[base] = f'<a href="{url}">{title}</a><script>var countPage=1;</script>'
        fetcher.pages[url] = article(title, CPA.replace('2026', '2027'))
        old = m.collect(2026, fetcher=fetcher, now='2026-12-01T00:00:00Z')
        fetcher.pages[base] = '<script>var countPage=1;</script>'
        fetcher.calls.clear()
        result = m.collect(2026, old, fetcher, now='2026-12-06T00:00:00Z')
        self.assertIn(url, fetcher.calls)
        entry = result['years']['2027']['cpa']
        self.assertEqual(entry['status'], 'published')
        self.assertEqual(entry['sessions'][0]['verifiedAt'], '2026-12-06T00:00:00Z')
        # Annual-plan seeds must not overwrite the more specific monthly source.
        self.assertIn('/202611/', result['years']['2026']['fund']['sessions'][-1]['sourceUrl'])

    def test_old_sources_cannot_escape_provider_article_boundary(self):
        old = m.collect(2026, fetcher=seeded_fetcher())
        for url in ['https://www.amac.org.cn/202612/t20261203_1.html',
                    m.PROVIDERS['cpa'][0] + 'extra/202612/t20261203_1.html']:
            modified = copy.deepcopy(old)
            modified['years']['2026']['cpa']['sessions'][0]['sourceUrl'] = url
            fetcher = seeded_fetcher()
            m.collect(2026, modified, fetcher)
            self.assertNotIn(url, fetcher.calls)

    def test_new_seed_failure_not_silently_assigned_to_2026(self):
        providers = copy.deepcopy(m.PROVIDERS)
        url = providers['cpa'][0] + '202612/t20261203_66207.html'
        providers['cpa'][2].append(url)
        with patch.object(m, 'PROVIDERS', providers):
            result = m.collect(2027, fetcher=FakeFetcher(fail={url}))
        entry = result['years']['2027']['cpa']
        self.assertEqual(entry['status'], 'stale')
        self.assertIn(url, entry['error'])

    def test_list_failure_remains_visible_even_when_known_dates_verify(self):
        fetcher = seeded_fetcher()
        base = m.PROVIDERS['intermediate'][0]
        fetcher.fail.add(base)
        result = m.collect(2026, fetcher=fetcher)
        for year in ('2026', '2027'):
            self.assertEqual(result['years'][year]['intermediate']['status'], 'stale')
            self.assertIn(base, result['years'][year]['intermediate']['error'])
        self.assertEqual(result['years']['2026']['intermediate']['sessions'][0]['date'], '2026-09-05')

    def test_cli_prints_actionable_source_error(self):
        result = {'years': {'2026': {'intermediate': {'status': 'stale', 'error': 'https://kjs.mof.gov.cn/ (HTTP 503)'}}}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'absent.json'
            with patch.object(m, 'collect', return_value=result), patch('builtins.print') as printed, patch.object(m, 'atomic_write') as writer:
                self.assertEqual(m.main(['--check', '--year', '2026', '--output', str(path)]), 1)
                self.assertTrue(any('kjs.mof.gov.cn' in str(c) and '503' in str(c) for c in printed.call_args_list))
                writer.assert_not_called()

    def test_atomic_write_and_check_no_write(self):
        # Temporary files remain outside the application; --check never calls writer.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'dates.json'
            m.atomic_write(path, {'version': 1})
            self.assertEqual(json.loads(path.read_text()), {'version': 1})
            with patch.object(m, 'collect', return_value={'years': {'2026': {'cpa': {'status': 'unpublished'}}}}), patch.object(m, 'atomic_write') as writer:
                self.assertEqual(m.main(['--check', '--year', '2026', '--output', str(path)]), 0)
                writer.assert_not_called()


if __name__ == '__main__':
    unittest.main()
