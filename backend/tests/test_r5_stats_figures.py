"""Offline analytical fixtures. All numerical comparisons use absolute error."""
import base64
import csv
import io
import json
import math
import re

import numpy as np
import pytest
from defusedxml import ElementTree
from PIL import Image

from app.agents import stats_engine as st
from app.agents.pub_figure import (PALETTES, build_paper_figure_bundle,
                                   render_png_preview_bytes, render_publication_figure)


def close(actual, expected, tol=1e-7):
    a, b = np.asarray(actual, float), np.asarray(expected, float)
    assert a.shape == b.shape and np.max(np.abs(a - b)) < tol, (a, b)


def audit(result):
    assert result['report_snippet_en'] and result['report_snippet_zh']
    assert isinstance(result['assumptions'], list)
    json.dumps(result, allow_nan=False)
    script = result['reproduce_python']
    assert 'from app.' not in script
    scope = {'print': lambda *args: None}
    exec(compile(script, '<reproduction>', 'exec'), scope)
    return scope['result']


def test_special_functions():
    for x in (.001, .25, .8, .9999):
        close(st.betai(2, 3, x), 6*x*x-8*x**3+3*x**4, 1e-11)
        close(st.betai(.5, .5, x), 2*math.asin(math.sqrt(x))/math.pi, 1e-11)
    for x in (.01, 1, 4, 40):
        close(st.gammp(.5, x), math.erf(math.sqrt(x)), 1e-11)
        close(st.gammq(3, x), math.exp(-x)*(1+x+x*x/2), 1e-11)


def test_distributions():
    close(st.norm_ppf(.975), 1.959963984540054, 1e-11)
    close(st.norm_cdf(1), .8413447460685429, 1e-11)
    close(st.t_cdf(1, 1), .75, 1e-11)
    close(st.t_ppf(.975, 4), 2.7764451051977987, 1e-11)
    close(st.chi2_ppf(.95, 2), -2*math.log(.05), 1e-11)
    close(st.chi2_cdf(3, 2), 1-math.exp(-1.5), 1e-11)
    close(st.f_cdf(3, 2, 6), .875, 1e-11)
    close(st.f_ppf(.95, 2, 6), 3*(20**(1/3)-1), 1e-11)


def test_student_welch_levene():
    r = st.run_statistical_test('ttest_independent', {'a': [1,2,3], 'b': [2,4,6,8]})
    close(r['student']['t'], -3/math.sqrt(77/30))
    close(r['student']['df'], 5)
    close(r['welch']['t'], -3/math.sqrt(2))
    close(r['welch']['df'], 216/53)
    close(r['levene']['W'], 160/49)
    close(r['cohens_d'], -3/math.sqrt(4.4))
    close(r['hedges_g'], -3/math.sqrt(4.4)*.75*math.sqrt(math.pi/2.5))
    assert r['recommended'] in r['report_snippet_en'] and r['recommended'] in r['report_snippet_zh']
    close(audit(r)['welch']['p'], .0999128643118)
    assert r['assumptions']


def test_paired_and_one_sample():
    r = st.ttest_paired([2,3,4,5,6], [1]*5)
    s = st.ttest_one_sample([2,3,4,5,6], 1)
    for result in (r, s):
        close(result['t'], 3*math.sqrt(2))
        close(result['cohens_dz'], 3/math.sqrt(2.5))
        close(result['p'], .01323559956368)
    close(r['ci95'], 3 + np.array([-1,1])*2.7764451051978/math.sqrt(2))


def test_anova_posthoc():
    r = st.anova_one_way([1,2,3], [3,4,5], [5,6,7])
    close([r[k] for k in ('F','df1','df2','p','eta2','omega2')], [12,2,6,.008,.8,22/31])
    close(r['groups'][1]['sem'], 1/math.sqrt(3))
    close(r['posthoc_holm'][1]['p_holm'], 3*r['posthoc_holm'][1]['p_raw'])
    close(r['posthoc_tukey'][0]['hsd'], 4.3391954765/math.sqrt(3))
    close(r['posthoc_tukey'][1]['q'], 4*math.sqrt(3))
    close(st.studentized_range_ppf(.95, 3, 120), 3.356138396)
    close(audit(r)['p'], .008)


def test_mann_whitney_ties():
    r = st.mann_whitney_u([1,2,2], [2,3,4])
    close([r['U1'], r['tie_correction'], r['r_rb']], [1,24,-7/9])
    close(r['p'], math.erfc(3.5/math.sqrt(9.3)))


def test_wilcoxon_ties_and_zero():
    r = st.wilcoxon_signed_rank([1,-2,2,3,0])
    close([r['W_plus'], r['W_minus'], r['z']], [7.5,2.5,2.5/math.sqrt(7.375)])


def test_kruskal_dunn():
    r = st.kruskal_wallis([1,2,2], [3,4,5], [6,7,8])
    h = 7.2/(1-6/720)
    close([r['H'], r['p']], [h, math.exp(-h/2)])
    close(r['posthoc_dunn'][1]['p_bonf'], 3*math.erfc(6/math.sqrt((7.5-6/96)*4/3)))


def test_chi_square():
    r = st.chi2_independence([[10,20],[20,10]])
    close(r['expected'], np.full((2,2),15))
    close([r['chi2'], r['cramers_v'], r['p']], [20/3, 1/3, math.erfc(math.sqrt(10/3))])
    assert st.chi2_independence([[1,1],[1,2]])['assumptions']


def test_fisher_exact():
    r = st.fisher_exact_2x2([[1,9],[11,3]])
    close([r['p'], r['odds_ratio']], [.00275945618522, 1/33])
    with pytest.raises(ValueError):
        st.fisher_exact_2x2([[1.2,9],[11,3]])


def test_adjustments():
    p = [.04,.01,.03,.5]
    close(st.adjust_pvalues(p), [4/75,.04,4/75,.5])
    close(st.adjust_pvalues(p,'holm'), [.09,.04,.09,.5])
    close(st.adjust_pvalues(p,'bonferroni'), [.16,.04,.12,1])


def test_normality():
    r = st.normality_diagnostics([-2,-1,0,1,2])
    close(r['jarque_bera'], 5/24*(1.7-3)**2)
    assert r['assumptions']


def test_correlations():
    r = st.correlation_analysis([1,2,3,4,5], [1,3,2,5,4])
    close(r['r'], .8)
    close(r['p'], 2/math.pi*(math.acos(.8)-.8*.6))
    close(r['ci95_fisherz'], [-.279640041969355,.9861961933012714])
    s = st.run_statistical_test('spearman', {'x':[1,2,2,4], 'y':[1,2,2,4]})
    close([s['rho'],s['p']], [1,4/24])
    close(st.correlation_analysis(range(10),range(10),'spearman')['p'], 0)


def test_ols_factorial_design():
    # Balanced factorial design. The interaction is orthogonal to both predictors.
    a, b = np.tile([-1,-1,1,1],2), np.tile([-1,1,-1,1],2)
    r = st.ols_regression(np.column_stack([a,a+b]), 4+a-b+a*b)
    close([c['coef'] for c in r['coefficients']], [4,2,-1])
    close([c['se'] for c in r['coefficients']], np.sqrt([.2,.4,.2]))
    close(r['vif'][1:], [2,2])
    close(r['leverage'], np.full(8,3/8))
    close(r['cooks_distance'], np.full(8,.2))
    close([r[k] for k in ('durbin_watson','rmse','mae','r2','r2_adj')], [2,1,1,2/3,8/15])
    close(audit(r)['r2'], 2/3)


@pytest.mark.parametrize('model,formula,expected', [
    ('pseudo_first_order', lambda x: 12*(1-np.exp(-.45*x)), {'q_e':12,'k1':.45}),
    ('first_order_decay', lambda x: np.exp(-.23*x), {'k1':.23}),
    ('pseudo_second_order', lambda x: .2*9**2*x/(1+1.8*x), {'q_e':9,'k2':.2}),
    ('langmuir', lambda x: 21*.15*x/(1+.15*x), {'q_max':21,'K_L':.15}),
    ('freundlich', lambda x: 7*x**.4, {'K_F':7,'n':2.5}),
])
def test_kinetics_and_isotherms(model, formula, expected):
    x = np.linspace(0,12,31)
    r = st.fit_scientific_model(model,x,formula(x),{'C0':20})
    for key, value in expected.items():
        close(r['params'][key],value)
    close([r['r2'],r['rmse']],[1,0])
    assert r['converged'] and len(r['residuals']) == len(x)
    if model == 'langmuir':
        close(audit(r)['R_L'],.25)


@pytest.mark.parametrize('unit,offset', [('K',0),('C',273.15)])
def test_arrhenius(unit,offset):
    t = np.arange(510.,681.,10.)
    r = st.fit_scientific_model('arrhenius',t-offset,3500*np.exp(-43/(.00831446261815324*t)),
                               {'temperature_unit':unit})
    close([r['params']['Ea_kJmol'],r['params']['A']], [43,3500])
    close(r['param_ci95']['Ea_kJmol'], [43,43])
    close(r['x_fit'][0],t[0]-offset)


def test_xps_doublet():
    x = np.linspace(280,300,501)[::-1]
    y = 3+.12*x+8*np.exp(-.5*((x-285)/.5)**2)+2*np.exp(-.5*((x-293)/1)**2)
    r = st.spectrum_deconvolution(x,y,{'spectrum_kind':'xps','baseline':'iterative'})
    a,b = sorted(r['peaks'], key=lambda peak: peak['center'])
    close([a['center'],b['center'],a['fwhm'],b['fwhm']],[285,293,1.177410022515,2.35482004503])
    close([a['area_pct'],b['area_pct']],[200/3,100/3])
    close(audit(r)['envelope'],y)
    bundle = build_paper_figure_bundle({'figure_type':'spectrum_deconv','data':dict(r,x=x,y=y)})
    assert bundle['ok'] and 'component_2' in bundle['csv_truth_text']


@pytest.mark.parametrize('kind,eta',[('lorentzian',1.),('pseudo_voigt',.35)])
def test_peak_mixture(kind,eta):
    x = np.linspace(-4,4,321)
    y = 6*(eta/(1+x*x)+(1-eta)*np.exp(-math.log(2)*x*x))
    peak = st.spectrum_deconvolution(x,y,{'peak_shape':kind,'baseline':'none'})['peaks'][0]
    close([peak['fwhm'],peak['area']],[2,6*(eta*math.pi+(1-eta)*math.sqrt(math.pi/math.log(2)))])


def test_xrd_scherrer():
    x = np.linspace(35,45,401)
    y = np.exp(-4*math.log(2)*((x-40)/.5)**2)
    opts = {'spectrum_kind':'xrd'}
    assert 'scherrer_nm' not in st.spectrum_deconvolution(x,y,opts)['peaks'][0]
    r = st.spectrum_deconvolution(x,y,dict(opts,wavelength=.15406))
    close(r['peaks'][0]['scherrer_nm'], .9*.15406/(math.radians(.5)*math.cos(math.radians(20))))


@pytest.mark.parametrize('depth',[0.,3.,5.])
def test_eis_intercepts(depth):
    x = np.linspace(2,10,61)
    y = np.sqrt(16+depth**2-(x-6)**2)-depth
    r = st.fit_scientific_model('eis_nyquist',x,y)
    assert r['converged'] and r['param_ci95']['Rct'] is not None
    assert render_publication_figure({'figure_type':'nyquist_eis','data':dict(r,x=x,y=y)})['ok']
    close([r['Rs'],r['Rct'],r['center_y'],r['r2']], [2,8,-depth,1])
    close(r['depression_angle_deg'],math.degrees(math.atan(depth/4)))
    close(audit(r)['params']['Rs'],2)


def test_reject_invalid_and_flag_nonconvergence():
    for bad in ([1,np.nan,2],[1,1,1]):
        with pytest.raises(ValueError):
            st.ttest_one_sample(bad)
    with pytest.raises(ValueError):
        st.fit_scientific_model('arrhenius',[300,320,340],[1,0,3])
    with pytest.raises(ValueError):
        st.spectrum_deconvolution(range(20),range(20))
    r = st.fit_scientific_model('pseudo_first_order',range(6),[0,1,1.3,2,3,3.4],{'max_iter':1})
    assert not r['converged'] and any('converg' in w for w in r['assumptions'])


GROUP = {'figure_type':'group_comparison','data':{
    'groups':[{'label':'A & B','values':[-4,-3,-2]}, {'label':'<C>','values':[1,2,3]}],
    'error':'ci95','stat_annotations':[{'pair':[0,1],'p':.004}]}}
SCATTER = {'figure_type':'scatter_fit', 'x_label':'α (s)', 'data':{
    'x':[.123456789012345,1,2], 'y':[1,3,5], 'fit_x':[0,1,2], 'fit_y':[1,3,5],
    'ci_lo':[.1,2,4], 'ci_hi':[2,4,6], 'params':{'slope':2.1234567890123}, 'r2':.98,'rmse':.02}}
SPECTRUM = {'figure_type':'spectrum_deconv','data':{'x':[1,2,3], 'y':[1,4,1],
    'baseline':[1,1,1], 'components':[[1,4,1]], 'envelope':[1,4,1], 'peaks':[{'center':2}]}}
KINETICS = {'figure_type':'kinetics_isotherm','data':{'series':[
    {'label':'A,1','x':[0,1,2], 'y':[0,1,1.5], 'x_fit':[0,1,2], 'y_fit':[0,1,1.5],
     'yerr':[0,.2,.1], 'params':{'k1':.75}}, {'label':'B','x':[0,1,2], 'y':[0,.5,.7]}]}}
EIS = {'figure_type':'nyquist_eis','data':{"Z'": [1,2,3], "-Z''": [0,1,0], 'Rs':1,'Rct':2,
       'fit_x':[1,2,3],'fit_y':[0,1,0]}}
PANELS = {'figure_type':'multi_panel','data':{'panels':[GROUP,SCATTER,SPECTRUM,EIS]}}


@pytest.mark.parametrize('spec,preset,mm,palette', [
    (GROUP,'nature_single',(89,68),'okabe_ito'),
    (SCATTER,'acs_single',(84,64),'tol_muted'),
    (SPECTRUM,'acs_double',(178,105),'nature_npg'),
    (KINETICS,'rsc_single',(83,64),'graphite_mono'),
    (EIS,'science_single',(55,50),'okabe_ito'),
    (PANELS,'nature_double',(183,110),'tol_muted'),
])
def test_svg_and_png(spec,preset,mm,palette):
    result = render_publication_figure(dict(spec,preset=preset,palette=palette))
    assert result['ok'], result.get('error')
    svg = result['svg']
    root = ElementTree.fromstring(svg)
    assert root.tag == '{http://www.w3.org/2000/svg}svg'
    assert [float(root.attrib[k][:-2]) for k in ('width','height')] == list(mm)
    assert result['palette'] == palette and result['preset'] == preset
    colors = {c.lower() for c in PALETTES[palette]} | {'#ffffff','#000000','#444444','#333333'}
    assert set(re.findall(r'#[a-f0-9]{6}',svg.lower())) <= colors
    assert not re.search(r'<(?:linearGradient|radialGradient|filter|image|script)\b',svg,re.I)
    assert 'nan' not in svg.lower()
    png = base64.b64decode(result['png_base64'],validate=True)
    assert png.startswith(b'\x89PNG\r\n\x1a\n')
    with Image.open(io.BytesIO(png)) as img:
        img.load()
        assert img.size == tuple(round(d*300/25.4) for d in mm)
        close(img.info['dpi'],[299.9994,299.9994],1e-6)  # nearest integer pixels per metre
        assert img.convert('L').getextrema()[0] < 100
    compile(result['matplotlib_script'],'<editable>', 'exec')
    if spec is GROUP:
        assert 'A &amp; B' in svg and '&lt;C&gt;' in svg and '**' in svg
        close(result['data_summary']['errors'], [4.30265272975/math.sqrt(3)]*2)
        assert all(float(rect.attrib['height']) >= 0 for rect in root.findall('{*}rect'))
    if spec in (SPECTRUM, SCATTER):
        assert 'fill-opacity' in svg
    if spec is EIS:
        pts = [(float(p.attrib['cx']),float(p.attrib['cy'])) for p in root.findall('{*}circle')]
        close(pts[1][0]-pts[0][0],pts[0][1]-pts[1][1],1e-10)
        assert 'Ω' in svg and 'baseline-shift="sub"' in svg
    if spec is PANELS:
        assert all(f'({c})' in svg for c in 'abcd')
    for p in root.iter():
        for axis,extent in zip('xy',mm):
            for key in (axis,'c'+axis,axis+'1',axis+'2'):
                if key in p.attrib:
                    assert 0 <= float(p.attrib[key]) <= extent


def test_bundle_full_precision():
    r = build_paper_figure_bundle({'figure_type':'multi_panel','data':{'panels':[SCATTER,KINETICS]}})
    assert r['ok'] and '(a)' in r['svg_text'] and '(b)' in r['svg_text']
    assert r['png_bytes'] == base64.b64decode(r['png_base64'])
    assert r['caption_zh'] and r['caption_en'] and r'\begin{figure}' in r['latex_snippet']
    assert 'figure.png' in r['latex_snippet']
    rows = list(csv.DictReader(io.StringIO(r['csv_truth_text'])))
    assert float(rows[0]['x']) == SCATTER['data']['x'][0]
    assert any(row['parameter']=='slope' and float(row['value'])==2.1234567890123 for row in rows)
    assert any(row['series']=='A,1' and row['yerr']=='0.2' for row in rows)
    assert any(row['record']=='fit' and row['ci_hi']=='6' for row in rows)
    assert '2.1234567890123' in r['matplotlib_script']


def test_fit_to_figure():
    x = np.arange(8.)
    y = 5*(1-np.exp(-.5*x)) + .01*np.cos(x)
    fit = st.fit_scientific_model('pseudo_first_order',x,y)
    spec = {'figure_type':'scatter_fit','data':dict(fit,x=x,y=y)}
    r = build_paper_figure_bundle(spec)
    assert r['ok'] and 'fill-opacity' in r['svg'] and 'RMSE' in r['svg']
    assert render_png_preview_bytes(spec,dpi=300) == r['png_bytes']
    assert len(list(csv.DictReader(io.StringIO(r['csv_truth_text'])))) >= len(x)+len(fit['x_fit'])


def test_no_invented_significance_or_truncated_series():
    bad = dict(GROUP['data'],stat_annotations=[{'pair':[0,1]}])
    assert not render_publication_figure(dict(GROUP,data=bad))['ok']
    assert not render_publication_figure(dict(SCATTER,data=dict(SCATTER['data'],y=[0])))['ok']
    assert not render_publication_figure(dict(SCATTER,data=dict(SCATTER['data'],converged=False)))['ok']


def test_unified_statistical_dispatch_and_repro():
    cases = [
        ('ttest_independent', {'a': [1, 2, 3, 4], 'b': [2.5, 3.5, 4.5, 5.5]}, None),
        ('ttest_paired', {'x': [2, 3, 4, 5, 6], 'y': [1, 1.5, 2, 2.5, 3]}, None),
        ('ttest_one_sample', {'a': [2, 3, 4, 5, 6], 'mu': 1.0}, None),
        ('anova_one_way', {'groups': [[1, 2, 3], [3, 4, 5], [5, 6, 7]]}, None),
        ('mann_whitney_u', {'x': [1, 2, 2, 3], 'y': [2, 3, 4, 5]}, None),
        ('wilcoxon_signed_rank', {'x': [1, -2, 2, 3, 0]}, None),
        ('kruskal_wallis', {'groups': [[1, 2, 2], [3, 4, 5], [6, 7, 8]]}, None),
        ('chi2_independence', {'observed': [[10, 20], [20, 10]]}, None),
        ('fisher_exact_2x2', {'table': [[1, 9], [11, 3]]}, None),
        ('normality_diagnostics', {'x': [-2, -1, 0, 1, 2]}, None),
        ('adjust_pvalues', {'pvalues': [0.04, 0.01, 0.03, 0.5]}, {'method': 'bh_fdr'}),
        ('correlation_analysis', {'x': [1, 2, 3, 4, 5], 'y': [1, 3, 2, 5, 4]}, {'method': 'pearson'}),
        ('ols_regression', {'X': [[1, 2], [2, 1], [3, 4], [4, 3], [5, 6], [6, 5]],
                            'y': [3, 3.5, 7.2, 7.1, 11.0, 10.8]}, {'feature_names': ['f1', 'f2']}),
    ]
    for test_type, data, opts in cases:
        res = st.run_statistical_test(test_type, data, opts)
        assert audit(res) is not None


def test_ftir_raman_and_custom_dpi_preview():
    x = np.linspace(400.0, 4000.0, 361)
    y = 0.2 + 1.5 * np.exp(-((x - 1650.0) / 80.0) ** 2) + 2.0 * np.exp(-((x - 3400.0) / 120.0) ** 2)
    for kind in ('ftir', 'raman'):
        r = st.fit_scientific_model('spectrum_deconvolution', x, y, {'spectrum_kind': kind, 'baseline': 'linear'})
        assert r['converged'] and r['n_peaks'] == 2
        close(sorted(pk['center'] for pk in r['peaks']), [1650.0, 3400.0], 1e-4)
    png150 = render_png_preview_bytes(dict(SCATTER, preset='acs_single'), dpi=150)
    with Image.open(io.BytesIO(png150)) as img:
        img.load()
        assert img.size == (round(84.0 * 150 / 25.4), round(64.0 * 150 / 25.4))
    with pytest.raises(ValueError):
        render_png_preview_bytes(SCATTER, dpi=0)
