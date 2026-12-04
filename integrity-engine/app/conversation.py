from dataclasses import dataclass

ALLOWED={
'idle':{'interviewer_speaking','candidate_speaking'},
'interviewer_speaking':{'candidate_speaking','listening','idle'},
'candidate_speaking':{'evaluating','clarifying','idle'},
'listening':{'candidate_speaking','idle'},
'clarifying':{'interviewer_speaking','candidate_speaking'},
'evaluating':{'interviewer_speaking','verification','closing'},
'verification':{'candidate_speaking','closing','interviewer_speaking'},
'closing':{'idle'},
}
@dataclass
class TurnController:
    state:str='idle'
    def transition(self,next_state:str)->dict:
        if next_state not in ALLOWED.get(self.state,set()): return {'accepted':False,'state':self.state,'reason':f'illegal transition {self.state}->{next_state}'}
        previous=self.state; self.state=next_state
        return {'accepted':True,'previous':previous,'state':self.state,'stop_tts':next_state=='candidate_speaking' and previous=='interviewer_speaking','start_no_response_timer':next_state=='listening'}
