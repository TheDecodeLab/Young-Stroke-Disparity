import unittest
from scripts import audit_v1281_remaining_tables as a

def synthetic_log():
    lines=[]
    levels={'sex':('MALE','FEMALE'),'race':('BLACK_AFRICAN_AMERICAN','WHITE'),
            'ethnicity':('HISPANIC_LATINO','NOT_HISPANIC_LATINO')}
    for scope in ('quality','P0','P1'):
        lines.append('SCOPE '+scope)
        for out in ('any','advanced','CT_HEAD','MRI_BRAIN','CTA_HEAD'):
            for field,(alt,ref) in levels.items():
                lines.append(f'GAIN {out} {field} {alt}_vs_{ref} adjusted_difference_in_added_codes_pp +1.20 nominal_95CI_pp [+0.50,+2.00]')
    return '\n'.join(lines+['STEP83_NUMERIC_MODEL_FAILURES 0'])

class RemainingTables(unittest.TestCase):
    def test_gain_direction_and_scope(self):
        rows=a.gain_rows(synthetic_log())
        assert len(rows['S6'])==15 and len(rows['S7'])==5
        assert rows['S6'][0][2]=='-1.20 (-2.00, -0.50)'
        assert rows['S6'][1][2]=='+1.20 (+0.50, +2.00)'
        with self.assertRaises(ValueError):
            a.gain_rows(synthetic_log().replace('MALE_vs_FEMALE','FEMALE_vs_MALE'))
        with self.assertRaises(ValueError):a.gain_rows(synthetic_log().replace('FAILURES 0','FAILURES 1'))

    def test_count_and_hash(self):
        assert a.count(25,100,True)=='25/100 (25.00)'
        with self.assertRaises(ValueError):a.count(101,100)
        assert a.hashes({'S1':[['Head CT','12345']]})!=a.hashes({'S1':[['Head CT','12346']]})
        assert a.hashes({'S15':[['rule1','Female vs male','−0.00 (−0.01, 0.01)']]})==a.hashes({'S15':[['rule1','Female vs male','+0.00 (-0.01, +0.01)']]})

    def test_selected_attribution_categories(self):
        counts={k:10 for k in a.ATTR}
        expected=a.attribution_rows(counts,100)
        assert len(expected)==7
        assert a.attribution_rows(dict(counts,TYPE_OTHER=5),100)==expected
        with self.assertRaises(ValueError):
            a.attribution_rows({k:v for k,v in counts.items() if k!='TYPE_UNKNOWN'},100)
        with self.assertRaises(ValueError):
            a.attribution_rows(dict(counts,TYPE_OTHER=101),100)
